------------------------------ MODULE Service ------------------------------
\* A service that can degrade and be repaired. With CanWedge, a crash while
\* degraded leaves it stuck for good.
CONSTANT CanWedge
VARIABLE status

Init == status = "reading"
Write   == status = "reading"  /\ status' = "writing"
Read    == status = "writing"  /\ status' = "reading"
Degrade == status \in {"reading", "writing"} /\ status' = "degraded"
Retry   == status = "degraded" /\ status' = "retrying"
Fail    == status = "retrying" /\ status' = "degraded"
Repair  == status = "degraded" /\ status' = "reading"
Crash   == CanWedge /\ status = "degraded" /\ status' = "wedged"
Idle    == status = "wedged" /\ UNCHANGED status

Next == Write \/ Read \/ Degrade \/ Retry \/ Fail \/ Repair \/ Crash \/ Idle
Spec == Init /\ [][Next]_status /\ WF_status(Next)

Up == status \in {"reading", "writing"}
Reading == status = "reading"
Writing == status = "writing"
AlwaysRecovers == []<>Up
=============================================================================
