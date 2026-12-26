#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write one random RV32IMAC + Zba/Zbb/Zbc/Zbs program for a seed.

Every program ends on its own: branches go forward, loops are counted, and the
trap handler steps over the instruction that trapped. x30 and x31 belong to the
trap handler, x28 and x29 count loops, x2 and x3 point into the data area. Every
third seed also moves memory protection (PMP) entries around.
"""
import argparse
import random

POOL = [r for r in range(4, 28)]
LOW = [r for r in range(8, 16)]  # registers the short instructions can name

RRR = """add sub sll slt sltu xor srl sra or and mul mulh mulhsu mulhu div divu
rem remu sh1add sh2add sh3add andn orn xnor max maxu min minu rol ror clmul
clmulh clmulr bclr bext binv bset""".split()
RR = "clz ctz cpop sext.b sext.h zext.h orc.b rev8".split()
RRI = "addi slti sltiu xori ori andi".split()
RSH = "slli srli srai rori bclri bexti binvi bseti".split()
AMO = """amoswap.w amoadd.w amoxor.w amoand.w amoor.w amomin.w amomax.w amominu.w
amomaxu.w""".split()
LOADS = [("lb", 1), ("lbu", 1), ("lh", 2), ("lhu", 2), ("lw", 4)]
STORES = [("sb", 1), ("sh", 2), ("sw", 4)]
BRANCH = "beq bne blt bge bltu bgeu".split()
CSRS = """mscratch mepc mcause mtval mstatus mie misa mtvec mhartid mvendorid
pmpcfg0 pmpcfg1 pmpaddr0 pmpaddr7""".split()
EDGE = [0, 1, 2, 31, 32, 0x7F, 0x80, 0xFF, 0x7FFF, 0x8000, 0xFFFF, 0x7FFFFFFF,
        0x80000000, 0x80000001, 0xFFFFFFFE, 0xFFFFFFFF]


class Program:
    def __init__(self, seed, blocks):
        self.pmp = seed % 3 == 0
        self.r = random.Random(seed)
        self.blocks = blocks
        self.recent = []
        self.labels = 0
        self.functions = []
        # A few small windows, so loads and stores meet each other often. The
        # two base registers are 4 KiB apart: same page offset, other address.
        self.windows = [self.r.randrange(-128, 127) * 16 for _ in range(3)]
        self.windows.append(self.r.randrange(0, 15) * 16)

    # --- operands
    def src(self):
        if self.recent and self.r.random() < 0.6:
            return self.r.choice(self.recent[-4:])
        return self.r.choice(POOL + [0])

    def dst(self):
        reg = self.r.choice(LOW if self.r.random() < 0.4 else POOL)
        self.recent.append(reg)
        return reg

    def label(self):
        self.labels += 1
        return f"L{self.labels}"

    def place(self, size, crooked=0.05):
        offset = self.r.choice(self.windows) + self.r.randrange(16)
        if self.r.random() >= crooked:
            offset -= offset % size
        return self.r.choice(["x2", "x3"]), offset

    # --- one or a few instructions
    def alu(self):
        r, kind = self.r, self.r.random()
        if kind < 0.55:
            a, b = self.src(), self.src()
            return [f"{r.choice(RRR)} x{self.dst()}, x{a}, x{b}"]
        if kind < 0.68:
            a = self.src()
            return [f"{r.choice(RR)} x{self.dst()}, x{a}"]
        if kind < 0.82:
            a = self.src()
            return [f"{r.choice(RRI)} x{self.dst()}, x{a}, {r.randrange(-2048, 2048)}"]
        if kind < 0.93:
            a = self.src()
            return [f"{r.choice(RSH)} x{self.dst()}, x{a}, {r.randrange(32)}"]
        if kind < 0.97:
            return [f"lui x{self.dst()}, {r.randrange(1 << 20)}"]
        return [f"li x{self.dst()}, {r.choice(EDGE)}"]

    def memory(self):
        out = []
        for _ in range(self.r.randrange(1, 5)):
            if self.r.random() < 0.5:
                name, size = self.r.choice(LOADS)
                base, offset = self.place(size)
                out.append(f"{name} x{self.dst()}, {offset}({base})")
            else:
                name, size = self.r.choice(STORES)
                base, offset = self.place(size)
                out.append(f"{name} x{self.src()}, {offset}({base})")
        return out

    def pointer(self):
        """Short loads and stores through x8 to x15."""
        base, offset = self.place(4, 0)
        p = self.r.choice(LOW)
        other = [x for x in LOW if x != p]
        out = [f"addi x{p}, {base}, {offset}"]
        for _ in range(self.r.randrange(1, 4)):
            x, step = self.r.choice(other), self.r.randrange(4) * 4
            out.append(f"{self.r.choice(['lw', 'sw'])} x{x}, {step}(x{p})")
        return out

    def atomic(self):
        r = self.r
        base, offset = self.place(4, 0.12)
        p = r.choice(POOL)
        out = [f"addi x{p}, {base}, {offset}"]
        order = r.choice(["", ".aq", ".rl", ".aqrl"])
        if r.random() < 0.6:
            value = self.src()
            return out + [f"{r.choice(AMO)}{order} x{self.dst()}, x{value}, (x{p})"]
        free = [x for x in POOL if x != p]
        out.append(f"lr.w{r.choice(['', '.aq', '.aqrl'])} x{r.choice(free)}, (x{p})")
        for _ in range(r.randrange(3)):
            out.append(f"add x{r.choice(free)}, x{r.choice(free)}, x{r.choice(free)}")
        out.append(f"sc.w{r.choice(['', '.rl', '.aqrl'])} x{r.choice(free)}, x{r.choice(free)}, (x{p})")
        return out + self.close()

    def reservations(self):
        """LR and SC on two addresses in any order. Only an SC to the address of
        the latest LR, with no other SC in between, may succeed."""
        r = self.r
        a, b = r.sample(sorted(set(self.windows)), 2) if len(set(self.windows)) > 1 else (0, 64)
        base = r.choice(["x2", "x3"])
        pa, pb, *free = r.sample(POOL, len(POOL))
        out = [f"addi x{pa}, {base}, {a}", f"addi x{pb}, {base}, {b}"]
        for _ in range(r.randrange(2, 6)):
            p = r.choice([pa, pb])
            if r.random() < 0.45:
                out.append(f"lr.w x{r.choice(free)}, (x{p})")
            else:
                out.append(f"sc.w x{r.choice(free)}, x{r.choice(free)}, (x{p})")
        return out + self.close()

    def close(self):
        """End any reservation. An SC after other memory accesses may fail or
        succeed, both are allowed, so no reservation may stay open."""
        used = {(w + step) // 64 for w in self.windows for step in (0, 64)}
        quiet = next(n for n in range(-32, 32) if n not in used) * 64
        return [f"addi x30, x2, {quiet}", "sc.w x0, x0, (x30)"]

    def protect(self):
        """Give one PMP entry a small area of the data, or change it."""
        r = self.r
        entry, area = r.randrange(7), r.choice(self.windows) & ~15
        base = r.choice(["data + 2048", "data + 6144"])
        size = r.choice([8, 16, 32, 64])
        area &= ~(size - 1)
        mode = r.choice([0x18, 0x18, 0x18, 0x08, 0x00])  # NAPOT, TOR, off
        if mode == 8 and entry == 0:
            mode = 0x18  # entry 0 would reach down to address 0 and cover the program
        rights = r.choice([0, 1, 3, 4, 5, 7])  # W without R is reserved
        lock = 0x80 if r.random() < 0.25 else 0
        shift = 8 * (entry % 4)
        out = [f"la x30, {base} + {area}", "srli x30, x30, 2"]
        if mode == 8:
            out += [f"csrw pmpaddr{entry - 1}, x30", f"addi x30, x30, {size // 4}"]
        elif size > 8:
            out.append(f"ori x30, x30, {size // 8 - 1}")
        out += [f"csrw pmpaddr{entry}, x30", f"csrr x{self.dst()}, pmpaddr{entry}",
                f"li x30, {0xFF << shift:#x}", f"csrc pmpcfg{entry // 4}, x30",
                f"li x30, {(mode | rights | lock) << shift:#x}", f"csrs pmpcfg{entry // 4}, x30",
                f"csrr x{self.dst()}, pmpcfg{entry // 4}"]
        return out

    def csr(self):
        r = self.r
        if r.random() < 0.5:
            return [f"csrr x{self.dst()}, {r.choice(CSRS)}"]
        op = r.choice(["csrrw", "csrrs", "csrrc"])
        if r.random() < 0.5:
            return [f"{op}i x{self.dst()}, mscratch, {r.randrange(32)}"]
        a = self.src()
        return [f"{op} x{self.dst()}, mscratch, x{a}"]

    def system(self):
        return [self.r.choice(["fence", "fence.i", "ebreak", ".half 0x9002", "ecall_m",
                               "fence rw, w", "nop"])]

    def raw(self):
        """Encodings picked at random where every outcome is harmless."""
        r = self.r
        rd, a, b = r.choice(POOL + [0]), r.choice(POOL + [0]), r.choice(POOL + [0])
        f3, f7 = r.randrange(8), r.randrange(128)
        kind = r.random()
        if kind < 0.45:
            op = r.choice([0x33, 0x33, 0x13, 0x13, 0x3B, 0x1B, 0x0B, 0x2B, 0x57, 0x77])
            b = b if op == 0x33 or r.random() < 0.5 else r.randrange(32)
            word = f7 << 25 | b << 20 | a << 15 | f3 << 12 | rd << 7 | op
            return [f".word {word:#010x}"]
        if kind < 0.60:
            base, offset = self.place(8, 0)
            op, imm = r.choice([0x03, 0x23]), offset & 0xFFF
            low = rd if op == 0x03 else imm & 31
            high = imm if op == 0x03 else (imm >> 5) << 5 | b
            word = high << 20 | int(base[1:]) << 15 | f3 << 12 | low << 7 | op
            return [f".word {word:#010x}"]
        if kind < 0.70:
            base, offset = self.place(8, 0)
            p = r.choice(POOL)
            word = f7 << 25 | b << 20 | p << 15 | r.choice([2, 2, f3]) << 12 | rd << 7 | 0x2F
            return [f"addi x{p}, {base}, {offset}", f".word {word:#010x}"] + self.close()
        if kind < 0.75:
            imm = r.choice([x for x in (0, 1, 2, 0x102, 0x120, r.randrange(4096))
                            if x not in (0x105, 0x302, 0x7B2)])
            keep = r.random() < 0.5
            word = imm << 20 | (0 if keep else a) << 15 | (0 if keep else rd) << 7 | 0x73
            return [f".word {word:#010x}"]
        bits = r.randrange(1 << 16)
        low, short = r.choice(LOW), r.random()
        if short < 0.45:  # arithmetic on x8 to x15
            half = 0x8001 | bits & 0x1FFC
        elif short < 0.65:  # c.addi, c.li, c.lui
            half = r.choice([0x0001, 0x4001, 0x6001]) | bits & 0x107C | low << 7
        elif short < 0.75:  # c.slli
            half = 0x0002 | bits & 0x107C | low << 7
        elif short < 0.85:  # c.mv, c.add
            half = 0x8002 | bits & 0x1000 | low << 7 | r.choice(POOL) << 2
        elif short < 0.93:  # c.addi4spn, with the all-zero word
            half = bits & 0x1FFC if r.random() < 0.8 else 0
        else:  # reserved quarter of the first quadrant
            half = 0x8000 | bits & 0x1FFC
        return [f".half {half:#06x}"]

    def simple(self):
        kind = self.r.random()
        for limit, make in ((0.46, self.alu), (0.68, self.memory), (0.74, self.pointer),
                            (0.79, self.atomic), (0.80, self.reservations), (0.84, self.csr), (0.86, self.system)):
            if kind < limit:
                return make()
        return self.raw()

    # --- control flow
    def straight(self, low, high):
        return [line for _ in range(self.r.randrange(low, high)) for line in self.simple()]

    def skip(self):
        end = self.label()
        a, b = self.src(), self.src()
        return [f"{self.r.choice(BRANCH)} x{a}, x{b}, {end}"] + self.straight(1, 5) + [f"{end}:"]

    def loop(self):
        top = self.label()
        body = self.straight(1, 6)
        if self.r.random() < 0.5:
            body += self.skip()
        if self.r.random() < 0.25:
            inner = self.label()
            body += [f"li x29, {self.r.randrange(1, 5)}", f"{inner}:"] + self.straight(1, 4)
            body += ["addi x29, x29, -1", f"bnez x29, {inner}"]
        return [f"li x28, {self.r.randrange(2, 9)}", f"{top}:"] + body + [
            "addi x28, x28, -1", f"bnez x28, {top}"]

    def call(self):
        name = f"F{len(self.functions)}"
        self.functions.append([f"{name}:"] + self.straight(1, 5) + ["ret"])
        if self.r.random() < 0.6:
            return [f"jal x1, {name}"]
        return [f"la x1, {name}", "jalr x1, 0(x1)"]

    def user(self):
        """Run a stretch in user mode; the ecall brings it back."""
        go = self.label()
        return [f"la x30, {go}", "csrw mepc, x30", "li x30, 0x1800",
                "csrc mstatus, x30", "mret", f"{go}:"] + self.straight(3, 12) + ["ecall"]

    def block(self):
        kind = self.r.random()
        if self.pmp and self.r.random() < 0.15:
            return self.protect()
        option = [self.r.choice([".option rvc", ".option rvc", ".option norvc"])]
        for limit, make in ((0.2, self.skip), (0.32, self.loop), (0.42, self.call),
                            (0.47, self.user)):
            if kind < limit:
                return option + make()
        return option + self.straight(2, 7)

    def text(self):
        r = self.r
        out = HEAD.splitlines()
        for reg in POOL:
            value = r.choice(EDGE) if r.random() < 0.4 else r.getrandbits(32)
            out.append(f"  li x{reg}, {value:#x}")
        for _ in range(self.blocks):
            out += self.block()
        out += [".option rvc", "j finish"]
        for body in self.functions:
            out += body
        out.append("finish:")
        for base in ("x2", "x3"):  # what memory holds in the end
            for window in self.windows:
                out += [f"  lw x5, {window + step}({base})" for step in range(0, 16, 4)]
        out += TAIL.splitlines()
        out += [f"  .word {r.getrandbits(32):#010x}" for _ in range(2048)]
        # .word and .half may start on any even address
        return "\n".join(line.replace(".word", ".4byte").replace(".half", ".2byte")
                         .replace("ecall_m", "ecall") for line in out) + "\n"


HEAD = """
.section .text.init
.globl _start
_start:
  j reset
.balign 4
trap:
  csrr x31, mcause
  csrr x30, mtval
  csrr x30, mstatus
  addi x30, x31, -8
  beqz x30, from_user
  csrr x31, mepc
  lhu x30, 0(x31)
  andi x30, x30, 3
  addi x30, x30, -3
  bnez x30, 1f
  addi x31, x31, 2
1:
  addi x31, x31, 2
  csrw mepc, x31
  mret
from_user:
  csrr x31, mepc
  addi x31, x31, 4
  csrw mepc, x31
  li x30, 0x1800
  csrs mstatus, x30
  mret
reset:
  la x5, trap
  csrw mtvec, x5
  li x5, -1
  csrw pmpaddr7, x5
  li x5, 0x1f000000
  csrw pmpcfg1, x5
  csrw mscratch, x0
  la x2, data + 2048
  la x3, data + 6144
  li x1, 0
  li x28, 0
  li x29, 0
"""

TAIL = """
  la x6, tohost
  li x5, 1
  sw x5, 0(x6)
.globl done
done:
  j done
.section .tohost, "aw", @progbits
.balign 64
.globl tohost
tohost: .dword 0
.balign 64
.globl fromhost
fromhost: .dword 0
.data
.balign 4096
data:
"""


def program(seed, blocks=60):
    return Program(seed, blocks).text()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=int)
    parser.add_argument("--blocks", type=int, default=60)
    args = parser.parse_args()
    print(program(args.seed, args.blocks), end="")
