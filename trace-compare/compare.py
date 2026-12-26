#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run random programs on CVA6 and on Spike and compare every instruction.

For each seed: write a program, assemble it, run it on the Verilator model and
on Spike, then walk both traces from the reset address to the end. The first
instruction that disagrees is reported, with what both sides did before it.
"""
import argparse
import collections
import itertools
import json
import multiprocessing
import os
import re
import subprocess
import sys
from pathlib import Path

import gen

START = 0x80000000
RTL = re.compile(r"^([0-3]) 0x([0-9a-f]+) \(0x([0-9a-f]+)\)(.*)$")
ISS = re.compile(r"^core +0: ([0-3]) 0x([0-9a-f]+) \(0x([0-9a-f]+)\)(.*)$")
REG = re.compile(r" ([xf]) ?(\d+) +0x([0-9a-f]+)")
MEM = re.compile(r" mem 0x([0-9a-f]+)")
Step = collections.namedtuple("Step", "mode pc insn reg value mem")
# CVA6 lists ecall and ebreak as executed, Spike only the trap they cause.
TRAPS = {0x00000073, 0x00100073, 0x9002}


def steps(path, pattern):
    """The instructions of a trace, from the reset address on."""
    started = False
    with open(path, encoding="utf-8", errors="replace") as trace:
        for line in trace:
            hit = pattern.match(line)
            if not hit:
                continue
            pc = int(hit[2], 16)
            started = started or pc == START
            if not started or int(hit[3], 16) in TRAPS:
                continue
            reg, mem = REG.search(hit[4]), MEM.search(hit[4])
            name = reg[1] + reg[2] if reg and reg[1] + reg[2] != "x0" else None
            yield Step(int(hit[1]), pc, int(hit[3], 16), name,
                       int(reg[3], 16) if name else None,
                       int(mem[1], 16) if mem else None)


def run(command, cwd, log, timeout):
    with open(log, "w", encoding="utf-8") as out:
        try:
            return subprocess.run(command, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                  timeout=timeout, check=False).returncode
        except subprocess.TimeoutExpired:
            return "timeout"


def disagreement(rtl, iss):
    """Name what differs between two steps, or None."""
    if rtl.pc != iss.pc:
        return "next instruction"
    if rtl.insn != iss.insn:
        return "instruction bits"
    if rtl.mode != iss.mode:
        return "privilege mode"
    if rtl.reg != iss.reg:
        return "register written"
    if rtl.value != iss.value:
        return "value written"
    if None not in (rtl.mem, iss.mem) and rtl.mem != iss.mem:
        return "memory address"
    return None


def walk(rtl_steps, iss_steps, tohost):
    """Compare step by step up to the write to tohost that ends a program."""
    before = collections.deque(maxlen=12)
    for count in itertools.count():
        rtl, iss = next(rtl_steps, None), next(iss_steps, None)
        if rtl is None or iss is None:
            who = "both" if rtl is iss else "spike" if rtl else "cva6"
            return count, f"{who} stopped early", rtl, iss, before
        difference = disagreement(rtl, iss)
        if difference or (rtl.reg is None and rtl.mem == tohost):
            return count, difference, rtl, iss, before
        before.append(rtl)


def show(step, text):
    if step is None:
        return "(trace ended)"
    wrote = f"  {step.reg}={step.value:#010x}" if step.reg else ""
    mem = f"  mem {step.mem:#010x}" if step.mem is not None else ""
    return f"{step.pc:#010x} {text.get(step.pc, '?'):<34}{wrote}{mem}"


def check(job):
    seed, opt = job
    work = Path(opt["out"]) / f"seed-{seed}"
    work.mkdir(parents=True, exist_ok=True)
    result = {"seed": seed, "verdict": "tool-error", "steps": 0}
    source, elf = work / "program.S", work / "program.elf"
    source.write_text(gen.program(seed, opt["blocks"]), encoding="utf-8")
    prefix = opt["prefix"]
    build = [prefix + "gcc", f"-march={opt['march']}", f"-mabi={opt['mabi']}", "-nostdlib",
             "-nostartfiles", "-static", f"-T{opt['ld']}", "-o", str(elf), str(source)]
    if run(build, work, work / "build.log", 60) != 0:
        result["detail"] = (work / "build.log").read_text()[:1500]
        return result
    names = subprocess.run([prefix + "nm", str(elf)], capture_output=True, text=True, check=True)
    symbols = {p[2]: p[0] for p in map(str.split, names.stdout.splitlines()) if len(p) == 3}
    listing = subprocess.run([prefix + "objdump", "-d", "-M", "no-aliases", str(elf)],
                             capture_output=True, text=True, check=True).stdout
    text = {}
    for line in listing.splitlines():
        hit = re.match(r"^([0-9a-f]{8}):\t([0-9a-f ]+?)\s*\t(.*)$", line)
        if hit:
            text[int(hit[1], 16)] = re.sub(r"\s+", " ", hit[3]).split(" <")[0]

    rtl_exit = run([opt["rtl"], "--seed", "1", "+debug_disable=1", str(elf),
                    "+tb_performance_mode", "+UVM_VERBOSITY=UVM_NONE", f"+elf_file={elf}",
                    "+core_name=cv32a6", "+time_out=400000", f"+tohost_addr={symbols['tohost']}"],
                   work, work / "rtl.log", 300)
    iss_exit = run([opt["spike"], f"--isa={opt['isa']}", "--priv=MU", "--steps=400000", "--log-commits", "--param-file", opt["param"],
                    "-l", str(elf)], work, work / "iss.log", 120)
    result["exit"] = [rtl_exit, iss_exit]

    tohost = int(symbols["tohost"], 16)
    count, difference, rtl, iss, before = walk(steps(work / "trace_rvfi_hart_00.dasm", RTL),
                                               steps(work / "iss.log", ISS), tohost)
    result["steps"] = count
    if difference is None:
        result["verdict"] = "same"
        for name in ("iss.log", "rtl.log", "trace_rvfi_hart_00.dasm", "program.elf", "program.S"):
            (work / name).unlink(missing_ok=True)
        return result
    # A wrong next instruction is the work of the one before it.
    late = difference == "next instruction" or not (rtl or iss)
    blame = before[-1] if late and before else rtl or iss
    if blame is None:
        result.update(verdict="tool-error", detail="no instruction in either trace")
        return result
    words = text.get(blame.pc, "?").split(" ")
    culprit = words[0]
    if culprit.startswith("csr") and len(words) > 1:
        culprit += " " + words[1].split(",")[1 if words[1].count(",") else 0]
    result.update(verdict="differs", what=difference, culprit=culprit,
                  before=[show(s, text) for s in before], cva6=show(rtl, text), spike=show(iss, text))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("rtl", "spike", "param", "ld", "prefix", "march", "mabi", "isa", "out"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--blocks", type=int, default=400)
    parser.add_argument("--name", default="as published")
    parser.add_argument("--expect", choices=["same", "differs"], default="same")
    opt = vars(parser.parse_args())
    for name in ("rtl", "spike", "param", "ld", "out"):
        opt[name] = os.path.abspath(opt[name])
    jobs = [(seed, opt) for seed in range(opt["first"], opt["first"] + opt["count"])]
    with multiprocessing.Pool(os.cpu_count()) as pool:
        results = []
        for r in pool.imap_unordered(check, jobs):
            results.append(r)
            print(f"seed {r['seed']}: {r['verdict']} {r['steps']} {r.get('what', '')} {r.get('culprit', '')}", flush=True)
    results.sort(key=lambda r: r["seed"])
    Path(opt["out"], "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")

    tally = collections.Counter(r["verdict"] for r in results)
    groups = collections.defaultdict(list)
    for r in results:
        if r["verdict"] == "differs":
            groups[r["what"], r["culprit"]].append(r)
    lines = [f"## {opt['name']}", "",
             f"{len(results)} programs, {sum(r['steps'] for r in results):,} instructions compared: "
             f"**{tally['same']} the same, {tally['differs']} differ, {tally['tool-error']} not run**", ""]
    if groups:
        lines += ["| what differs | at | programs | first seed |", "| --- | --- | --- | --- |"]
        ordered = sorted(groups.items(), key=lambda g: -len(g[1]))
        lines += [f"| {what} | `{who}` | {len(rs)} | {rs[0]['seed']} |" for (what, who), rs in ordered]
        for (what, who), rs in ordered[:8]:
            r = min(rs, key=lambda x: x["steps"])
            lines += ["", f"### {what} at `{who}`, seed {r['seed']}", "```"]
            lines += ["         " + s for s in r["before"]]
            lines += ["CVA6     " + r["cva6"], "Spike    " + r["spike"], "```"]
    for r in [r for r in results if r["verdict"] == "tool-error"][:2]:
        lines += ["", f"Not run, seed {r['seed']}:", "```", r.get("detail", ""), "```"]
    report = "\n".join(lines) + "\n"
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)
    if tally["tool-error"]:
        sys.exit("some programs did not run")
    met = tally["differs"] == 0 if opt["expect"] == "same" else tally["differs"] > 0
    sys.exit(0 if met else f"expected {opt['expect']}, got {dict(tally)}")


if __name__ == "__main__":
    main()
