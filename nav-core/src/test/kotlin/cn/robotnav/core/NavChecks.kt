package cn.robotnav.core

import kotlin.math.*
import kotlin.random.Random

private fun box(x0:Double,y0:Double,x1:Double,y1:Double)=listOf(Vec2(x0,y0),Vec2(x1,y0),Vec2(x1,y1),Vec2(x0,y1))
internal fun navMap(extra:List<List<Vec2>> = emptyList())=simHallMap(extra)

private fun Checks.planChecks() {
    val robot=RobotGeometry()
    test("Robot / envelope radius and per-point speed bound") {
        // Mecanum: rotation centre at the geometric centre of the 700 x 600 outline.
        near(robot.envelopeRadiusM,hypot(0.35,0.30),"R",1e-12)
        near(RobotGeometry(axleFromRearM=0.08).envelopeRadiusM,hypot(0.62,0.30),"rear-axle R",1e-12)
        near(robot.envelopeSpeed(0.05,-0.1),0.05+0.1*robot.envelopeRadiusM,"envelope",1e-12)
        near(robot.envelopeSpeed(0.03,0.0,-0.04),0.05,"diagonal translation",1e-12)
        near(robot.maxInPlaceYawRate,0.10/robot.envelopeRadiusM,"in-place",1e-12)
        near(robot.bodyDistance(Vec2(1.0,0.0)),1.0-0.35,"front distance",1e-12)
        near(robot.bodyDistance(Vec2(-1.0,0.0)),1.0-0.35,"rear distance",1e-12)
        near(robot.bodyDistance(Vec2(0.0,0.0)),0.0,"inside")
    }
    test("Footprint / quick check never contradicts the exact polygon test") {
        val map=navMap(); val checker=FootprintChecker(map,robot); val r=Random(3); var quick=0
        repeat(3000) {
            val p=Pose2(r.nextDouble(0.0,10.0),r.nextDouble(0.0,8.0),r.nextDouble(-PI,PI))
            if(checker.quickFree(p)) { quick++; check(checker.exactFree(p)) { "quickFree but colliding at $p" } }
        }
        check(quick>200) { "quick check too conservative ($quick)" }
    }
    test("Footprint / rotating about the rear axle sweeps the front into a wall") {
        val checker=FootprintChecker(navMap(),RobotGeometry(axleFromRearM=0.08))
        val nearWall=Pose2(1.5,0.6,0.0) // body faces +x, sides 0.3 m from the south wall
        check(checker.exactFree(nearWall))
        check(!checker.exactFree(nearWall.copy(yaw=-PI/2))) { "front swing into wall not detected" }
    }
    test("Footprint / turning about the centre (mecanum) keeps the same spot clear") {
        val checker=FootprintChecker(navMap(),robot)
        val nearWall=Pose2(1.5,0.6,0.0)
        check(checker.exactFree(nearWall) && checker.exactFree(nearWall.copy(yaw=-PI/2))) { "centre rotation swept into the wall" }
    }
    test("Dubins / endpoints, curvature bound and length >= straight distance") {
        val r=Random(5)
        repeat(300) {
            val a=Pose2(r.nextDouble(-3.0,3.0),r.nextDouble(-3.0,3.0),r.nextDouble(-PI,PI))
            val b=Pose2(r.nextDouble(-3.0,3.0),r.nextDouble(-3.0,3.0),r.nextDouble(-PI,PI))
            val path=DubinsPath.shortest(a,b,0.6) ?: error("no Dubins path $a -> $b")
            val pts=path.sample(a,0.01)
            check(pts.last().pose.position.distance(b.position)<1e-6) { "end mismatch" }
            check(abs(wrapAngle(pts.last().pose.yaw-b.yaw))<1e-6)
            check(pts.all { abs(it.curvature)<=1/0.6+1e-9 })
            check(path.length>=a.position.distance(b.position)-1e-9)
        }
    }
    val planningRobot=NavConfig().planningRobot
    val planner=HybridPlanner(navMap(),planningRobot)
    val checker=FootprintChecker(navMap(),planningRobot)
    test("HybridPlanner / detours around the block with the true footprint") {
        val start=Pose2(1.5,4.0,0.0); val goal=Vec2(8.5,4.0)
        val plan=planner.plan(start,goal)
        check(plan.success) { "plan failed: ${plan.error}" }
        check(plan.points.first().pose==start)
        check(plan.points.last().pose.position.distance(goal)<=0.05+1e-9)
        check(plan.points.all { checker.exactFree(it.pose) }) { "colliding sample" }
        check(plan.points.all { abs(it.curvature)<=1/planningRobot.minTurnRadiusM+1e-9 })
        check(plan.points.zipWithNext().all { (a,b)->a.pose.position.distance(b.pose.position)<=0.051 }) { "sampling gap" }
        check(plan.points.any { it.pose.y<2.5 || it.pose.y>5.5 }) { "did not go around the block" }
        check(plan.length<12.0) { "detour too long ${plan.length}" }
        check(planner.plan(start,goal).points==plan.points) { "not deterministic" }
    }
    test("HybridPlanner / honours goal heading") {
        val plan=planner.plan(Pose2(1.5,1.5,0.0),Vec2(2.5,6.5),PI)
        check(plan.success) { plan.error ?: "" }
        check(abs(wrapAngle(plan.points.last().pose.yaw-PI))<=0.08)
    }
    test("HybridPlanner / turns around without reversing when the goal is behind") {
        val plan=planner.plan(Pose2(3.0,1.4,0.0),Vec2(1.5,1.4))
        check(plan.success) { plan.error ?: "" }
        check(plan.points.zipWithNext().all { (a,b)-> cos(a.pose.yaw)*(b.pose.x-a.pose.x)+sin(a.pose.yaw)*(b.pose.y-a.pose.y)>=-1e-9 }) { "reverse motion" }
    }
    test("HybridPlanner / free-heading goal that only fits facing away from an obstacle") {
        val goal=Vec2(3.5,4.0) // facing east the front would be 0.38 m from the block
        val plan=planner.plan(Pose2(1.5,4.0,0.0),goal)
        check(plan.success) { plan.error ?: "" }
        check(plan.points.all { checker.exactFree(it.pose) } && plan.points.last().pose.position.distance(goal)<=0.05+1e-9)
    }
    test("HybridPlanner / rejects unreachable or blocked goals") {
        check(!planner.plan(Pose2(1.5,4.0,0.0),Vec2(5.0,4.0)).success) { "goal inside block accepted" }
        check(!planner.plan(Pose2(0.3,4.0,0.0),Vec2(8.0,4.0)).success) { "start against wall accepted" }
        val sealed=navMap(listOf(box(4.5,0.02,5.5,2.5),box(4.5,5.5,5.5,7.98)))
        check(!HybridPlanner(sealed,planningRobot).plan(Pose2(1.5,4.0,0.0),Vec2(8.5,4.0)).success) { "sealed hall crossed" }
    }
    test("HybridPlanner / in-place rotation only when allowed") {
        val spin=planningRobot.copy(allowInPlaceRotation=true)
        val plan=HybridPlanner(navMap(),spin).plan(Pose2(2.0,6.5,0.0),Vec2(1.0,6.5))
        check(plan.success) { plan.error ?: "" }
        val noSpin=planner.plan(Pose2(2.0,6.5,0.0),Vec2(1.0,6.5))
        check(noSpin.points.none { it.inPlace })
    }
}

private fun Checks.trackChecks() {
    val robot=RobotGeometry()
    val straight=(0..200).map { TrajectoryPoint(Pose2(it*0.01,0.0,0.0),0.0,it*0.01) }
    test("Tracker / envelope, no reverse, gentle acceleration, arrival") {
        val t=RegulatedPurePursuit(robot); var pose=Pose2(0.0,0.02,0.05); var last=0.0; var arrived=false
        repeat(1200) {
            val out=t.update(pose,straight,0.05,0.1)
            check(out.fault==null) { out.fault!! }
            val c=out.command
            check(c.linearMps>=0 && robot.envelopeSpeed(c.linearMps,c.angularRadps)<=0.1+1e-9)
            check(c.linearMps-last<=0.1*0.05+1e-9) { "acceleration jump" }
            last=c.linearMps
            if(out.arrived) { arrived=true; return@test }
            pose=if(abs(c.angularRadps)<1e-9 || c.linearMps<1e-9) Pose2(pose.x+c.linearMps*0.05*cos(pose.yaw),pose.y+c.linearMps*0.05*sin(pose.yaw),wrapAngle(pose.yaw+c.angularRadps*0.05))
                   else advance(pose,c.angularRadps/c.linearMps,c.linearMps*0.05)
        }
        check(arrived) { "never arrived" }
    }
    test("Tracker / safety cap applies immediately and off-path is a fault") {
        val t=RegulatedPurePursuit(robot)
        repeat(60) { t.update(Pose2(0.0,0.0,0.0),straight,0.05,0.1) }
        check(t.update(Pose2(0.0,0.0,0.0),straight,0.05,0.0).command.linearMps==0.0)
        check(RegulatedPurePursuit(robot).update(Pose2(0.5,0.6,0.0),straight,0.05,0.1).fault!=null)
        check(RegulatedPurePursuit(robot).update(Pose2(0.0,0.0,0.0),straight,0.5,0.1).command==MotionCommand.STOP)
    }
}

private fun Checks.localizationV2Checks() {
    val map=navMap()
    val mount=Pose3.fromRpy(0.25,0.0,1.0,0.0,0.0,0.0)
    val solver=TagPoseSolver(map,mapOf("front" to mount))
    test("TagPoseSolver / recovers the vehicle pose from tag geometry") {
        val truth=Pose2(2.0,3.0,0.3)
        val dets=simulatedDetections(map,truth,"front",mount,1000)
        check(dets.size>=2) { "fixture sees ${dets.size} tags" }
        val obs=solver.solve(dets,1,1).observation ?: error("rejected")
        near(obs.pose.x,2.0,"x",1e-9); near(obs.pose.y,3.0,"y",1e-9); near(obs.pose.yaw,0.3,"yaw",1e-9)
        check(obs.tagCount==dets.size)
    }
    test("TagPoseSolver / drops an outlier tag and rejects disagreement") {
        val truth=Pose2(2.0,3.0,0.3)
        val dets=simulatedDetections(map,truth,"front",mount,1000)
        val bad=dets[0].copy(camTag=Pose3(dets[0].camTag.r,doubleArrayOf(dets[0].camTag.t[0]+0.5,dets[0].camTag.t[1],dets[0].camTag.t[2])))
        val obs=solver.solve(listOf(bad)+dets.drop(1)+dets.drop(1),1,1).observation ?: error("rejected")
        check(obs.pose.position.distance(truth.position)<1e-6)
        check(solver.solve(listOf(bad,dets[1]),1,2).observation==null) { "two disagreeing tags accepted" }
        check(solver.solve(listOf(dets[0].copy(cameraId="unknown")),1,3).observation==null)
        val tilted=dets.map { it.copy(camTag=Pose3.fromRpy(0.0,0.0,0.0,0.4,0.0,0.0).compose(it.camTag)) }
        check(solver.solve(tilted,1,4).observation==null) { "tilted/inconsistent base accepted" }
    }
    fun wheels(fl:Long,fr:Long,rl:Long,rr:Long)=longArrayOf(fl,fr,rl,rr)
    fun same(t:Long)=wheels(t,t,t,t)
    test("Mecanum / inverse and forward kinematics agree with the firmware formulas") {
        val k=MecanumKinematics(0.4)
        val w=k.wheelSpeeds(MotionCommand(0.05,0.1,-0.03))
        near(w[0],0.05+0.03-0.04,"FL"); near(w[1],0.05-0.03+0.04,"FR"); near(w[2],0.05-0.03-0.04,"RL"); near(w[3],0.05+0.03+0.04,"RR")
        val back=k.twist(w); near(back.linearMps,0.05,"vx"); near(back.lateralMps,-0.03,"vy"); near(back.angularRadps,0.1,"w")
        val strafe=k.wheelSpeeds(MotionCommand(0.0,0.0,0.1))
        check(strafe.contentEquals(doubleArrayOf(-0.1,0.1,0.1,-0.1))) { "left strafe pattern ${strafe.toList()}" }
        rejects("lever") { MecanumKinematics(0.0) }
        val p=integrateTwist(Pose2(1.0,2.0,PI/2),MotionCommand(0.1,0.0,0.05),2.0)
        near(p.x,1.0-0.1,"world x of body-left motion"); near(p.y,2.0+0.2,"world y of body-forward motion")
    }
    test("Odometry / straight, sideways, turn, counter wrap and jump") {
        val o=Odometry(1000.0,MecanumKinematics(0.4)); o.feed(same(0),0); for(i in 1..10) o.feed(same(100L*i),10L*i)
        near(o.latest!!.x,1.0,"x",1e-9); near(o.latest!!.y,0.0,"y",1e-9)
        val s=Odometry(1000.0,MecanumKinematics(0.4)); s.feed(same(0),0)
        for(i in 1..5) s.feed(wheels(-100L*i,100L*i,100L*i,-100L*i),10L*i)
        near(s.latest!!.x,0.0,"strafe x",1e-9); near(s.latest!!.y,0.5,"strafe y",1e-9); near(s.latest!!.yaw,0.0,"strafe yaw",1e-9)
        o.feed(wheels(1000-160,1000+160,1000-160,1000+160),120)
        near(o.latest!!.yaw,0.16/0.4,"yaw",1e-9)
        val wrap=Odometry(1000.0); val top=Int.MAX_VALUE.toLong()-50
        wrap.feed(same(top),0); wrap.feed(same(Int.MIN_VALUE.toLong()+49),10)
        near(wrap.latest!!.x,0.1,"wrapped counters",1e-9)
        val epoch=o.epoch; o.feed(same(500_000),300); check(o.latest!!.x==0.0 && o.epoch==epoch+1) { "counter jump was integrated" }
    }
    test("PoseEstimator / encoder bridge bounded by time and distance") {
        val odo=Odometry(1000.0)
        val est=PoseEstimator(LocalizationGate(map).apply { resetSession(1) },odo)
        odo.feed(same(0),900); odo.feed(same(0),1000)
        val obs=PoseObservation(1,1,1000,map.mapId,map.calibrationId,Pose2(2.0,2.0,0.0),0.5,100.0,2,true)
        check(est.accept(obs,1010))
        odo.feed(same(20),1100)
        near(est.current(1100)!!.x,2.02,"bridged x",1e-9)
        check(est.current(1301)==null) { "bridged past 300 ms" }
        val est2=PoseEstimator(LocalizationGate(map).apply { resetSession(1) },odo)
        check(est2.accept(obs.copy(sequence=2,capturedMs=1100),1110))
        odo.feed(same(80),1200)
        check(est2.current(1200)==null) { "bridged past 5 cm" }
    }
}

private fun Checks.policyAndLinkChecks() {
    val robot=RobotGeometry()
    val policy=ClearancePolicy(robot)
    fun ranges(m:Double,valid:Boolean=true,age:Long=10)=(0 until WireProtocol.ULTRASONIC_COUNT).map { RangeReading(it,m,valid,age) }
    test("ClearancePolicy / invalid, stale and missing data stop") {
        check(policy.evaluate(0.1,0.0,ranges(2.0,valid=false),LidarScan(emptyList(),0),0).stop)
        check(policy.evaluate(0.1,0.0,ranges(2.0,age=200),LidarScan(emptyList(),0),0).stop)
        check(policy.evaluate(0.1,0.0,ranges(2.0),null,0).stop)
        check(policy.evaluate(0.1,0.0,ranges(2.0).take(5),LidarScan(emptyList(),0),0).stop) { "v1 five-sensor report accepted" }
        check(policy.evaluate(0.1,0.0,ranges(2.0),LidarScan(emptyList(),0),300).stop) { "stale lidar accepted" }
        check(!ClearancePolicy(robot,ClearanceThresholds(lidarRequired=false)).evaluate(0.1,0.0,ranges(2.0),null,0).stop)
    }
    test("ClearancePolicy / slow zone, stop zone and direction relevance") {
        near(policy.evaluate(0.1,0.0,ranges(0.7),LidarScan(emptyList(),0),0).speedCapMps,0.08,"slow")
        check(policy.evaluate(0.1,0.0,ranges(0.5),LidarScan(emptyList(),0),0).stop)
        val behind=LidarScan(listOf(Vec2(robot.rearX-0.3,0.0)),0)
        check(!policy.evaluate(0.1,0.0,ranges(2.0),behind,0).stop) { "point behind stopped forward motion" }
        check(policy.evaluate(0.0,0.1,ranges(2.0),behind,0).stop) { "point behind ignored during rotation" }
        check(policy.evaluate(0.1,0.0,ranges(2.0),LidarScan(listOf(Vec2(robot.frontX+0.3,0.0)),0),0).stop)
        // Mecanum: relevance follows the direction of travel, not just "forward".
        val front=LidarScan(listOf(Vec2(robot.frontX+0.3,0.0)),0); val right=LidarScan(listOf(Vec2(0.0,-robot.halfWidth-0.3)),0)
        check(policy.evaluate(-0.1,0.0,ranges(2.0),behind,0).stop) { "point behind ignored while reversing" }
        check(!policy.evaluate(-0.1,0.0,ranges(2.0),front,0).stop) { "point ahead stopped a reverse move" }
        check(policy.evaluate(0.0,0.0,ranges(2.0),right,0,lateral=-0.1).stop) { "point on the right ignored while strafing right" }
        check(!policy.evaluate(0.0,0.0,ranges(2.0),right,0,lateral=0.1).stop) { "point on the right stopped a left strafe" }
        check(policy.evaluate(0.0,0.0,ranges(2.0),right,0).stop) { "standing still must count every point" }
    }
    test("Protocol v2 / STATUS roundtrip through the stream parser") {
        val s=StatusFrame(0x12345678,9,StatusFrame.STATE_ARMED,0x17,0x0102,intArrayOf(1,500,800,65535,0,1,2,3),0xfd,0x81,
            longArrayOf(-5,70000,0,-1),0xfffffffeL)
        val bytes=WireProtocol.encode(StatusFrame.encode(s))
        check(bytes.size==16+48)
        val parsed=FrameParser().feed(byteArrayOf(0,0x5a)+bytes)
        check(StatusFrame.decode(parsed.single())==s) { "status changed" }
        check(StatusFrame.decode(WireFrame(WireProtocol.STATUS,1,1,ByteArray(48).also { it[0]=4 }))==null) { "unknown state accepted" }
        rejects("five ranges") { StatusFrame(1,0,0,0,0,IntArray(5),0,0,LongArray(4),0) }
        rejects("two encoders") { StatusFrame(1,0,0,0,0,IntArray(8),0,0,LongArray(2),0) }
        for(t in listOf(WireProtocol.CLEAR_REQUEST,WireProtocol.START_REQUEST)) check(WireProtocol.decode(WireProtocol.encode(WireFrame(t,3,7)))!=null)
    }
    test("Esp32Link / quantisation rounds toward safety") {
        check(Esp32Link.quantize(MotionCommand(0.0999,0.0),robot)==Triple(99,0,0))
        check(Esp32Link.quantize(MotionCommand(0.05,-0.0729),robot)==Triple(50,0,-72))
        check(Esp32Link.quantize(MotionCommand(-0.0599,0.0,0.0459),robot)==Triple(-59,45,0)) { "reverse/lateral not truncated toward zero" }
        check(Esp32Link.quantize(MotionCommand(0.0707,0.0,-0.0707),robot)==Triple(70,-70,0))
        rejects("over envelope") { Esp32Link.quantize(MotionCommand(0.1,0.1),robot) }
        rejects("diagonal over envelope") { Esp32Link.quantize(MotionCommand(0.08,0.0,0.08),robot) }
    }
    test("Esp32Link / adopts MCU session, sequences frames, reports reconnects") {
        val sent=ArrayList<WireFrame>()
        val link=Esp32Link({ b -> sent.addAll(FrameParser().feed(b)); true },robot)
        check(!link.sendStop() && sent.isEmpty()) { "sent without session" }
        val status=StatusFrame(77,0,0,0,0,IntArray(8),0xff,0,LongArray(4),0)
        link.feed(WireProtocol.encode(StatusFrame.encode(status)),100)
        check(link.session==77L && link.sessionEpoch==1 && link.statusFresh(150) && !link.statusFresh(300))
        link.sendStop(); link.sendVelocity(MotionCommand(0.05,0.0)); link.sendArm()
        check(sent.map { it.sequence }==listOf(0L,1L,2L) && sent.all { it.session==77L })
        link.feed(WireProtocol.encode(StatusFrame.encode(status)),120)
        check(link.lastStatusMs==100L) { "replayed STATUS refreshed the link" }
        link.feed(WireProtocol.encode(StatusFrame.encode(status.copy(session=78))),130)
        check(link.session==78L && link.sessionEpoch==2)
        link.disconnect(); check(link.session==null && link.sessionEpoch==3)
    }
}

private fun SimHarness.ready():Boolean { run(600); return nav.clearFaults() }

private fun Checks.closedLoopChecks() {
    test("ClosedLoop / plan, remote start sequence, smooth detour and arrival") {
        val h=SimHarness(navMap(),Pose2(1.5,4.0,0.0))
        check(h.ready()) { h.nav.reason }
        h.nav.selectTarget(Vec2(8.5,4.0))
        check(h.nav.plan(null,h.nowMs)) { h.nav.reason }
        check(h.nav.start(h.nowMs)) { h.nav.reason }
        val checker=FootprintChecker(h.map,h.config.robot)
        val done=h.run(240_000) {
            check(checker.exactFree(h.plant.pose,0.0)) { "collision at ${h.plant.pose}" }
            check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }
            h.nav.state==NavState.ARRIVED
        }
        check(done) { "not arrived: ${h.nav.state} ${h.nav.reason}" }
        check(h.plant.pose.position.distance(Vec2(8.5,4.0))<0.15) { "stopped at ${h.plant.pose}" }
        check(h.maxEnvelopeSeen<=0.1+1e-6) { "envelope ${h.maxEnvelopeSeen}" }
        h.run(1000); check(h.mcu.state==StatusFrame.STATE_LOCKED && h.plant.linear<1e-3) { "MCU still running after arrival" }
    }
    test("ClosedLoop / remote start refused without key switch or wireless e-stop") {
        for(setup in listOf<(SimEsp32)->Unit>({ it.keyAllowed=false },{ it.estopOnline=false },{ it.estopReleased=false })) {
            val h=SimHarness(navMap(),Pose2(1.5,4.0,0.0)); setup(h.mcu)
            check(h.ready()); h.nav.selectTarget(Vec2(3.0,4.0)); check(h.nav.plan(null,h.nowMs))
            check(h.nav.start(h.nowMs))
            h.run(3000)
            check(h.nav.state==NavState.LOCKED && h.nav.reason.startsWith("启动失败")) { "${h.nav.state} ${h.nav.reason}" }
            check(h.plant.pose.position.distance(Vec2(1.5,4.0))<1e-6) { "moved without permission" }
        }
    }
    fun running():SimHarness {
        val h=SimHarness(navMap(),Pose2(1.5,1.4,0.0)); check(h.ready())
        h.nav.selectTarget(Vec2(8.5,1.4)); check(h.nav.plan(null,h.nowMs)) { h.nav.reason }; check(h.nav.start(h.nowMs))
        check(h.run(3000) { h.nav.state==NavState.RUNNING }) { h.nav.reason }
        h.run(3000); return h
    }
    test("ClosedLoop / camera loss stops within the bridge window") {
        val h=running(); h.cameraEnabled=false; val t0=h.nowMs
        check(h.run(1000) { h.nav.state==NavState.LOCKED }) { "kept running blind" }
        check(h.nowMs-t0<=450) { "took ${h.nowMs-t0} ms" }
        check(h.nav.reason.contains("定位"))
    }
    test("ClosedLoop / unknown obstacle: stop before contact, operator maps it, replan, finish") {
        val h=running()
        val block=box(4.0,0.9,4.4,1.9)
        h.world.unknown.add(block)
        check(h.run(60_000) { h.nav.state==NavState.LOCKED }) { "never stopped" }
        val gap=h.plant.pose.let { p -> block.minOf { h.config.robot.bodyDistance(p.toBody(it)) } }
        check(gap>0.8) { "stopped too close to re-plan: $gap" }
        check(h.nav.snapshot(h.nowMs).blockingPoints.isNotEmpty()) { "no obstacle points for the operator" }
        h.run(500)
        check(!h.nav.clearFaults() && h.nav.reason.contains("未知障碍")) { "cleared with the obstacle fault: ${h.nav.reason}" }
        check(h.nav.addObstacle(box(0.5,7.0,0.8,7.3)) && !h.nav.clearFaults()) { "a drawing elsewhere resolved the fault" }
        check(h.nav.addObstacle(block)) // drawn over the blocking points: the fault resolves by itself
        check(h.nav.clearFaults()) { h.nav.reason }
        h.nav.selectTarget(Vec2(8.5,1.4))
        check(h.nav.plan(null,h.nowMs)) { "replan failed: ${h.nav.reason}" }
        check(h.nav.start(h.nowMs))
        check(h.run(240_000) { h.nav.state==NavState.ARRIVED || h.nav.state==NavState.LOCKED }) { "timeout" }
        check(h.nav.state==NavState.ARRIVED) { "${h.nav.reason}" }
    }
    test("ClosedLoop / transient obstacle: confirm refused while present, accepted once it has gone") {
        val h=running()
        val block=box(4.0,0.9,4.4,1.9)
        h.world.unknown.add(block)
        check(h.run(60_000) { h.nav.state==NavState.LOCKED }) { "never stopped" }
        // Bring it right up to the car: confirmation must be refused while the sensors still see it.
        val p=h.plant.pose; val near=box(p.x+0.6,p.y-0.2,p.x+0.8,p.y+0.2)
        h.world.unknown.clear(); h.world.unknown.add(near); h.run(400)
        check(!h.nav.confirmObstacleGone(h.nowMs) && h.nav.reason.contains("仍检测到障碍")) { h.nav.reason }
        h.world.unknown.clear(); h.lidarEnabled=false; h.run(500)
        check(!h.nav.confirmObstacleGone(h.nowMs) && h.nav.reason.contains("雷达")) { "stale lidar accepted: ${h.nav.reason}" }
        h.lidarEnabled=true; h.run(400)
        check(h.nav.confirmObstacleGone(h.nowMs)) { h.nav.reason }
        check(h.nav.state==NavState.LOCKED && h.nav.snapshot(h.nowMs).blockingPoints.isEmpty())
        check(h.nav.clearFaults()) { h.nav.reason }
        check(!h.nav.confirmObstacleGone(h.nowMs))
    }
    test("ClosedLoop / serial loss, MCU session change and control stall all lock") {
        val a=running(); a.serialConnected=false
        check(a.run(1000) { a.nav.state==NavState.LOCKED }); a.run(800) // MCU watchdog (250 ms) + actuator lag
        check(a.mcu.state==StatusFrame.STATE_LOCKED && a.plant.linear<1e-3) { "MCU watchdog did not latch: mcu=${a.mcu.state} v=${a.plant.linear} nav=${a.nav.reason}" }
        val b=running(); b.nav.onSerialDisconnected(); b.step()
        check(b.nav.state==NavState.LOCKED && b.nav.reason.contains("会话")) { b.nav.reason }
        b.run(1000); check(b.nav.state==NavState.LOCKED) { "auto-recovered after reconnect" }
        val c=running(); c.nav.tick(c.nowMs+500)
        check(c.nav.state==NavState.LOCKED && c.nav.reason.contains("卡顿"))
    }
}

internal fun navChecks(c:Checks) {
    c.planChecks(); c.trackChecks(); c.localizationV2Checks(); c.policyAndLinkChecks(); c.closedLoopChecks(); c.lidarChecks(); c.holonomicChecks(); c.followChecks(); c.gnssChecks(); c.tiltChecks()
}
