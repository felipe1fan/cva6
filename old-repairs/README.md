# Old faults put back

Does the comparison in `trace-compare` find faults that the project repaired
itself? Each patch here undoes one repair. The list was fixed before the first
run and the programs were not changed for it.

Rule: every commit from 2026-09-26 to 2026-12-18 that repairs how the
processor behaves and touches `core/`. Left out:

- 68 repairs of units `profile_perf32_axi` does not have (MMU, hypervisor,
  S-mode, Zcmp and Zcmt, AES, OBI, ECC, RV64).
- 19 more that the settings of this target switch off: triggers, CV-X-IF,
  Zicbom, Zkn, the two-phase load (needs an MMU), non-idempotent regions, big
  endian. `b8e5d39f dff80776 56cfe006 09bf0d7f 2b182093 5b6cf2da 36b80045 d6633f6e 0994825c f3c057a5 af597214 4146ee8d cf1f9377 c9dbeb8e 0e244613 814ea7ec 165d79b1 ff984fa9 5c95edd3`
- 6 that cannot be undone one by one: the code was rewritten since, or the
  commit mixes several changes. `12862528 28bf5bb0 cf21ffb1 8bf6edcd 6828cd62 764b218f`

A patch may still change nothing in this target. The workflow therefore
compares the C++ that Verilator writes with that of the published design, and
says so when they are the same.

| undone repair | what it repaired |
| --- | --- |
| c0bd2316 | Do not set mstatus.FS to Dirty for a dropped FPU instruction |
| 4afba83b | Fix 32-bit AMOs on the upper word of a 64-bit bus |
| ecd3d0de | Report a load bus error as a load access fault |
| 38fd5b2f | Bump cvfpu to fix a divider hang after a flush |
| ad074054 | Route read responses by the arbiter grant index |
| ad93fcbb | Do the minstret and minstreth writes instead of the increment on RV32 |
| b4e1a357 | Reject reserved rm encodings outside the FP16ALT format |
| 722c67a4 | Fix store buffer flush in the cycle of a commit |
| 52159165 | Flush the pipeline on writes to the interrupt CSRs |
| 8ebf2aea | Clear mstatus.MPRV when dret returns below M-mode |
| e7af7f35 | Preserve pmpaddr0 on NAPOT readback for G=1 |
| 8b2d0a11 | Fix counteren checks for RVH=1 and RVS=0 |
| a71e81cb | Clear the low bits of dpc on write |
| 8a90a483 | Give menvcfg senvcfg and henvcfg their own FIOM bit |
| 5fd58ad4 | Guard the dcsr read of an ebreak with DebugEn alone |
| 55132272 | Decoder Reject same-format FP conversions |
| 1f1c4375 | Fix mtvec WARL readback and trap dispatch coherence |
| 294ac207 | fix RV32 HPM high-half read |
| 5eee2cf7 | Give LR the load page fault causes detected in the LSU |
| 3355b55c | Keep LR on the AMO path of the store unit |
| 82a32d58 | Do not grant an AMO that the HPDcache adapter does not send |
| ccc411a1 | Keep an AMO in the AMO buffer until its response |
| 398727c7 | Do not accept an AMO while the previous one enters the AMO buffer |
| ab57165b | mark FP state dirty on fflags updates |
| f6a6b9d5 | Bound the HPDcache write-buffer timeout |
| 4e6e8b37 | misaligned LR raises load-address-misaligned not store-address-misalig |
| ad99b0f6 | Flush after PMP CSR writes |
| a8ba697c | Report the page fault instead of the PMP access fault on a load or sto |
| 34f21833 | Check LR as a load in the MMU and PMP 3606 3394 |
| 68f31ecb | Abort cancelled slot-1 mult ops at the mispredict |
| 7726d13b | Fix trap CSR update on ebreak entry to Debug Mode |
| 00bb5e08 | Fix PMP priority of unlocked entries in M-mode |
| 715ca958 | gate vector operations FP16ALT and FP8 decoding on the FPU config |
| 6ee4cb7d | add missing reset value in caches adapters |
| 1dcee263 | Release a load that faults during its translation from the LSU bypass  |
| 8fe2449f | Fix for the consecutive pop req after a push n pop at status cnt = 1 |
| a63189e0 | Release a faulting two-phase load once from the LSU bypass FIFO |
| e64675ed | Use the single-precision divider of fpnew for an FPU with F only |
| ff13c8d7 | Decode the compressed FP loads and stores from the precision they need |
| e41ea999 | Keep the mstatush fields when RV32 software writes mstatus |
| d4a779b9 | Forward the third FP operand again |
| 6170c2dd | Clear mtval on an interrupt taken into M-mode |
