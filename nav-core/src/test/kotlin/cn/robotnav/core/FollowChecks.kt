package cn.robotnav.core

import kotlin.math.*

internal fun Checks.followChecks() {
    val robot=RobotGeometry(); val cfg=FollowConfig(enabled=true)
    val ctl=FollowController(robot,cfg)
    test("Follow / controller approaches, faces the badge, holds in the band, backs off when too close") {
        // Badge 3 m ahead and 1 m left: move toward it, turn left.
        val (c,hold)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(3.0,1.0),0.1)
        check(hold==null && c.linearMps>0 && c.lateralMps>0 && c.angularRadps>0) { "$c $hold" }
        check(robot.envelopeSpeed(c.linearMps,c.angularRadps,c.lateralMps)<=robot.maxEnvelopeSpeedMps+1e-12)
        // Inside the band: zero translation, still facing.
        val (h,why)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(1.55,0.3),0.1)
        check(why=="已在跟随距离内" && h.linearMps==0.0 && h.lateralMps==0.0 && h.angularRadps>0) { "$h $why" }
        // Closer than the band: back away from the badge (still facing it); hold if nothing behind is clear.
        for(d in listOf(1.2,0.6)) {
            val (b,r)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(d,0.3),0.1)
            check(b.linearMps<0 && b.lateralMps<0 && r!!.contains("后退")) { "d=$d $b $r" }
            val (stay,r2)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(d,0.3),0.1) { false }
            check(hypot(stay.linearMps,stay.lateralMps)==0.0 && r2!!.contains("原地等待")) { "d=$d $stay $r2" }
        }
        // Badge behind the car: turn to face it first (the camera looks forward), no translation yet.
        val (b,_)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(-3.0,0.1),0.1)
        check(hypot(b.linearMps,b.lateralMps)<1e-12 && abs(b.angularRadps)>0.1) { "$b" }
        // External clearance cap.
        val (capped,_)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(5.0,0.0),0.03)
        check(hypot(capped.linearMps,capped.lateralMps)<=0.03+1e-12)
    }
    test("Follow / config validation and badge id must not clash with map tags") {
        rejects("min > distance") { FollowConfig(distanceM=1.0,minDistanceM=1.5) }
        rejects("give up < hold") { FollowConfig(lostHoldMs=1000,giveUpMs=500) }
        rejects("badge = map tag") { SimHarness(simHallMap(),Pose2(1.5,1.5,0.0),NavConfig(follow=FollowConfig(enabled=true,tagId=0))) }
    }
    test("Follow / disabled by default and refused without the badge in view") {
        val off=SimHarness(simHallMap(),Pose2(1.5,1.5,0.0)); off.run(600); check(off.nav.clearFaults())
        off.person=Vec2(4.0,1.5); off.run(300)
        check(!off.nav.startFollow(off.nowMs) && off.nav.reason.contains("未开启"))
        val h=SimHarness(simHallMap(),Pose2(1.5,1.5,0.0),NavConfig(follow=cfg)); h.run(600); check(h.nav.clearFaults())
        check(!h.nav.startFollow(h.nowMs) && h.nav.reason.contains("未看到")) { h.nav.reason }
    }
    test("ClosedLoop / follow a walking badge wearer, hold when lost, give up after 5 s") {
        val h=SimHarness(simHallMap(),Pose2(1.5,1.5,0.0),NavConfig(follow=cfg))
        h.person=Vec2(4.0,1.5)
        h.run(600); check(h.nav.clearFaults()) { h.nav.reason }
        check(h.nav.startFollow(h.nowMs)) { h.nav.reason }
        fun gap()=h.plant.pose.position.distance(h.person!!)
        check(h.run(40_000) { check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }; h.nav.state==NavState.RUNNING && abs(gap()-1.5)<0.15 && abs(h.plant.linear)<0.005 })
            { "did not settle: gap ${gap()} ${h.nav.reason}" }
        // Walk east along the aisle at 0.08 m/s; the car keeps up at a sensible distance.
        h.personRoute=listOf(Vec2(7.5,1.5)); var minGap=9.0; var maxGap=0.0
        h.run(50_000) {
            check(h.nav.state==NavState.RUNNING) { "${h.nav.state}: ${h.nav.reason}" }
            minGap=min(minGap,gap()); maxGap=max(maxGap,gap()); false
        }
        check(h.person!!.distance(Vec2(7.5,1.5))<1e-9) { "person did not arrive" }
        check(minGap>1.0 && maxGap<2.3) { "gap range $minGap..$maxGap" }
        check(abs(gap()-1.5)<0.2 && h.plant.pose.x>5.5) { "ended at ${h.plant.pose}, gap ${gap()}" }
        check(h.maxEnvelopeSeen<=0.1+1e-6)
        // The wearer disappears: hold first, then leave follow mode stopped.
        h.person=null; h.run(1000)
        check(h.nav.state==NavState.RUNNING && h.nav.follow && h.nav.reason.contains("原地等待")) { h.nav.reason }
        check(h.run(6000) { h.nav.state!=NavState.RUNNING }) { "never gave up" }
        check(h.nav.state==NavState.IDLE && !h.nav.follow && h.nav.reason.contains("退出跟随")) { "${h.nav.state} ${h.nav.reason}" }
        h.run(1500); check(abs(h.plant.linear)<1e-3 && abs(h.plant.lateral)<1e-3) { "still moving after giving up" }
    }
    test("ClosedLoop / follow round the block corner without entering the stop zone") {
        // Same walk as the browser demo: the wearer turns the block's corner, the direct line would graze it.
        val h=SimHarness(simHallMap(),Pose2(1.5,4.0,0.0),NavConfig(follow=cfg))
        h.person=Vec2(3.6,4.0)
        h.run(600); check(h.nav.clearFaults()); check(h.nav.startFollow(h.nowMs)) { h.nav.reason }
        check(h.run(3000) { h.nav.state==NavState.RUNNING }) { h.nav.reason }
        // The route loops: after reaching the east end the wearer walks straight back toward the car.
        h.personRoute=listOf(Vec2(3.6,1.5),Vec2(8.0,1.5))
        var detour=false; var backedOff=false
        h.run(200_000) {
            if(h.nav.reason.contains("后退")) backedOff=true
            check(h.nav.state==NavState.RUNNING) { "${h.nav.state}: ${h.nav.reason} at ${h.plant.pose} person ${h.person} ranges ${h.mcu.ranges.joinToString { "%.2f".format(it) }} v=${h.plant.linear} vy=${h.plant.lateral} w=${h.plant.angular}" }
            if(h.nav.reason=="绕开障碍跟随") detour=true
            false
        }
        check(detour) { "never needed to steer round the corner" }
        check(backedOff) { "never backed off when the wearer walked back" }
        check(h.plant.pose.position.distance(h.person!!)<2.5) { "lost contact: ${h.plant.pose} vs ${h.person}" }
    }
    test("Follow / controller holds instead of squeezing past when every direction is blocked") {
        val (c,why)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(3.0,0.0),0.1) { false }
        check(hypot(c.linearMps,c.lateralMps)==0.0 && why!!.contains("原地等待"))
        val (side,why2)=ctl.command(Pose2(0.0,0.0,0.0),Vec2(3.0,0.0),0.1) { it.lateralMps>0.01 }
        check(side.lateralMps>0 && why2=="绕开障碍跟随") { "$side $why2" }
    }
    test("ClosedLoop / follow: wearer stepping in close makes the car back off, never push forward") {
        val h=SimHarness(simHallMap(),Pose2(1.5,1.5,0.0),NavConfig(follow=cfg))
        h.person=Vec2(3.0,1.5)
        h.run(600); check(h.nav.clearFaults()); check(h.nav.startFollow(h.nowMs)) { h.nav.reason }
        h.run(10_000)
        h.personRoute=listOf(Vec2(2.6,1.5)); h.personSpeedMps=0.3
        val x0=h.plant.pose.x
        h.run(5000)
        check(h.plant.pose.x<=x0+0.02) { "moved toward a close wearer: ${h.plant.pose.x-x0}" }
        check(h.nav.state==NavState.RUNNING && h.plant.pose.position.distance(h.person!!)>1.3) { "${h.nav.reason} gap ${h.plant.pose.position.distance(h.person!!)}" }
    }
}
