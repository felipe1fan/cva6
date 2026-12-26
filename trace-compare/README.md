# Random programs, CVA6 against Spike

An experiment in this fork, not part of CVA6. It uses free tools only.

```mermaid
flowchart LR
  gen[gen.py: random program] --> rtl[CVA6 in Verilator]
  gen --> iss[Spike]
  rtl --> cmp[compare.py: every instruction]
  iss --> cmp
  cmp --> out[first instruction that disagrees]
```

The workflow `trace-compare.yml` runs the same programs on several builds of CVA6:

| build | must be |
| --- | --- |
| as published | the same as Spike |
| closed bug 2455 put back (`faults/closed-bug-2455.patch`) | caught |
| the memory protection bug closed by PR 3767 put back (`faults/closed-pmp-3767.patch`) | caught |
| a planted fault in the store buffer (`faults/planted-store-search.patch`) | caught |

The faulty builds show that the check can fail. Without them, a clean result says nothing.

Not covered: interrupts, floating point, virtual memory, debug mode, 64-bit targets.
