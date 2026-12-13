# First empirical baseline and interruption challenge

Verified subject 7844b8a901c45d60e9df6e9533896db6569818a4, run 47340066670, job 145065301758, artifact 15843057515. 43/43 checks, 292 measured operations, zero unexpected exceptions. Admission p50/p95 ms: 1 client 7.096/7.519; 4 clients 27.462/257.800; 8 clients 68.019/159.995. Admission ops/s 136.425, 44.163, 86.413 respectively. Claim ops/s 119.852, 213.546, 180.472. Evidence from actual job logs; raw artifact not independently decoded in this pass. Sequential phases increase aggregate size; connection establishment included; no causality or production scale claim.

Next challenge executes actual backend termination before/after commit and observes server-reported blocking with pg_blocking_pids. No historical model or receipt edits. Single aggregate remains the correctness baseline; normalized storage and transport qualification outstanding. No production modifications.
