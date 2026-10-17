package cn.robotnav.core

import kotlin.math.*

private fun box(x0:Double,y0:Double,x1:Double,y1:Double)=listOf(Vec2(x0,y0),Vec2(x1,y0),Vec2(x1,y1),Vec2(x0,y1))

/** 10 x 8 m room split at y=4 by a wall with one 0.85 m doorway at x=5: 0.6 m wide side fits, 0.7 m long side does not. */
private fun doorwayMap()=MapData(1,"DOORWAY","DOORWAY-CAL",true,0.05,box(0.0,0.0,10.0,8.0),
    listOf(box(0.05,3.9,4.575,4.1),box(5.425,3.9,9.95,4.1)),VehicleConfig(0.35,0.1,0.1,0.3,0.1),emptyList())

/** Ideal kinematic plant: applies each command exactly for dt (isolates the tracker from lag and sensing). */
private fun trackIdeal(tracker:PathTracker,robot:RobotGeometry,start:Pose2,plan:PathPlan,goalYaw:Double?,maxSteps:Int=8000):Pair<Pose2,Boolean> {
    var p=start
    repeat(maxSteps) {
        val out=tracker.update(p,plan.points,0.05,robot.maxEnvelopeSpeedMps,goalYaw)
        check(out.fault==null) { "tracker fault ${out.fault} at $p" }
        val c=out.command
        check(robot.envelopeSpeed(c.linearMps,c.angularRadps,c.lateralMps)<=robot.maxEnvelopeSpeedMps+1e-9) { "envelope exceeded: $c" }
        if(out.arrived) return p to true
        p=integrateTwist(p,c,0.05)
    }
    return p to false
}

internal fun Checks.holonomicChecks() {
    val robot=RobotGeometry()
    val hall=simHallMap()
    test("HolonomicPlanner / sideways goal is a straight lateral move, heading kept") {
        val planner=HolonomicPlanner(hall,robot)
        val plan=planner.plan(Pose2(2.0,2.0,0.0),Vec2(2.0,1.2))
        check(plan.success) { plan.error ?: "" }
        check(plan.points.none { it.inPlace } && plan.points.all { abs(it.pose.yaw)<1e-9 }) { "turned for a sideways move" }
        check(plan.length<0.8+1e-6) { "length ${plan.length}" }
        check(plan.points.last().pose.position.distance(Vec2(2.0,1.2))<1e-9)
    }
    test("HolonomicPlanner / detour around the block, footprint clear everywhere") {
        val planner=HolonomicPlanner(hall,robot); val checker=FootprintChecker(hall,robot)
        val plan=planner.plan(Pose2(1.5,4.0,0.0),Vec2(8.5,4.0))
        check(plan.success) { plan.error ?: "" }
        check(plan.points.all { checker.exactFree(it.pose) })
        check(plan.length>=7.0 && plan.length<9.5) { "length ${plan.length}" }
        check(plan.points.zipWithNext().all { (a,b) -> a.pose.position.distance(b.pose.position)<=0.05+1e-9 }) { "gap in samples" }
        check(planner.plan(Pose2(1.5,4.0,0.0),Vec2(8.5,4.0)).points==plan.points) { "not deterministic" }
    }
    test("HolonomicPlanner / goal heading is reached by a swept in-place turn") {
        val plan=HolonomicPlanner(hall,robot).plan(Pose2(1.5,1.5,0.0),Vec2(3.0,1.5),PI/2)
        check(plan.success) { plan.error ?: "" }
        check(plan.points.any { it.inPlace }) { "no in-place turn" }
        near(wrapAngle(plan.points.last().pose.yaw-PI/2),0.0,"final yaw",1e-9)
    }
    test("HolonomicPlanner / doorway only fits turned sideways: turn first, then go through") {
        val map=doorwayMap()
        val plan=HolonomicPlanner(map,robot).plan(Pose2(5.0,2.0,0.0),Vec2(5.0,6.0))
        check(plan.success) { plan.error ?: "" }
        val travel=plan.points.filter { !it.inPlace }.drop(1)
        check(travel.all { abs(abs(it.pose.yaw)-PI/2)<1e-9 }) { "did not travel sideways-on" }
        check(plan.points.takeWhile { it.inPlace || it.s==0.0 }.any { it.inPlace }) { "no turn at the start" }
    }
    test("HolonomicPlanner / unreachable and blocked goals are refused") {
        val planner=HolonomicPlanner(hall,robot)
        check(!planner.plan(Pose2(1.5,4.0,0.0),Vec2(5.0,4.0)).success) { "goal inside the block accepted" }
        check(!planner.plan(Pose2(1.5,4.0,0.0),Vec2(20.0,4.0)).success) { "goal outside the map accepted" }
        check(!planner.plan(Pose2(0.2,0.2,0.0),Vec2(3.0,3.0)).success) { "colliding start accepted" }
        var calls=0
        check(planner.plan(Pose2(1.5,4.0,0.0),Vec2(8.5,4.0)) { ++calls>0 }.error!!.contains("取消")) { "cancel ignored" }
    }
    test("HolonomicTracker / follows lateral, detour and doorway plans to the goal within the envelope") {
        val cases=listOf(Triple(hall,Pose2(2.0,2.0,0.0),Vec2(2.0,1.2)),Triple(hall,Pose2(1.5,4.0,0.0),Vec2(8.5,4.0)),
            Triple(doorwayMap(),Pose2(5.0,2.0,0.0),Vec2(5.0,6.0)))
        for((map,start,goal) in cases) {
            val plan=HolonomicPlanner(map,robot).plan(start,goal); check(plan.success)
            val checker=FootprintChecker(map,robot.copy(marginM=0.01))
            val (end,arrived)=trackIdeal(HolonomicTracker(robot),robot,start,plan,null)
            check(arrived && end.position.distance(goal)<=0.05) { "ended at $end" }
            check(checker.exactFree(end))
        }
    }
    test("HolonomicTracker / goal heading, cross-track fault and invalid input") {
        val start=Pose2(1.5,1.5,0.0)
        val plan=HolonomicPlanner(hall,robot).plan(start,Vec2(3.0,1.5),PI/2)
        val (end,arrived)=trackIdeal(HolonomicTracker(robot),robot,start,plan,PI/2)
        check(arrived && abs(wrapAngle(end.yaw-PI/2))<=0.08) { "ended at $end" }
        val t=HolonomicTracker(robot)
        check(t.update(Pose2(1.5,2.0,0.0),plan.points,0.05,0.1).fault!=null) { "0.5 m off the path accepted" }
        check(HolonomicTracker(robot).update(start,plan.points,0.0,0.1).fault!=null)
        check(HolonomicTracker(robot).update(start,plan.points.take(1),0.05,0.1).fault!=null)
        // The external clearance cap is respected.
        val capped=HolonomicTracker(robot); var c=MotionCommand.STOP
        val lateral=HolonomicPlanner(hall,robot).plan(Pose2(2.0,2.0,0.0),Vec2(2.0,1.2))
        repeat(40) { c=capped.update(Pose2(2.0,2.0,0.0),lateral.points,0.05,0.03).command }
        check(hypot(c.linearMps,c.lateralMps)<=0.03+1e-9 && c.lateralMps<0) { "cap ignored: $c" }
    }
    test("ClosedLoop / mecanum: sideways goal with a goal heading, full stack") {
        val h=SimHarness(hall,Pose2(2.0,2.0,0.0))
        h.run(600); check(h.nav.clearFaults()) { h.nav.reason }
        h.nav.selectTarget(Vec2(2.0,1.2),PI/2)
        check(h.nav.plan(null,h.nowMs)) { h.nav.reason }
        check(h.nav.start(h.nowMs)) { h.nav.reason }
        var maxLateral=0.0
        val done=h.run(120_000) {
            maxLateral=max(maxLateral,abs(h.plant.lateral))
            check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }
            h.nav.state==NavState.ARRIVED
        }
        check(done) { "not arrived: ${h.nav.state} ${h.nav.reason}" }
        check(h.plant.pose.position.distance(Vec2(2.0,1.2))<0.1 && abs(wrapAngle(h.plant.pose.yaw-PI/2))<0.12) { "ended at ${h.plant.pose}" }
        check(maxLateral>0.03) { "never moved sideways (max ${maxLateral})" }
        check(h.maxEnvelopeSeen<=0.1+1e-6)
    }
    test("ClosedLoop / differential fallback mode still plans forward arcs and arrives") {
        val h=SimHarness(hall,Pose2(1.5,4.0,0.0),NavConfig(driveMode=DriveMode.DIFFERENTIAL))
        h.run(600); check(h.nav.clearFaults())
        h.nav.selectTarget(Vec2(8.5,4.0)); check(h.nav.plan(null,h.nowMs)) { h.nav.reason }; check(h.nav.start(h.nowMs))
        var maxLateral=0.0
        check(h.run(240_000) { maxLateral=max(maxLateral,abs(h.plant.lateral)); h.nav.state==NavState.ARRIVED || h.nav.state==NavState.LOCKED })
        check(h.nav.state==NavState.ARRIVED) { h.nav.reason }
        check(maxLateral<1e-9) { "differential mode moved sideways" }
    }
}
