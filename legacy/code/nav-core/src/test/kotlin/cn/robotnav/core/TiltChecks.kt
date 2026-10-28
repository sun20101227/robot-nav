package cn.robotnav.core

import kotlin.math.*

internal fun Checks.tiltChecks() {
    test("NavigationLoop / MCU fault bits are explained in words") {
        check(NavigationLoop.mcuFaultText(0x4000)=="车体倾斜或姿态传感器失效")
        check(NavigationLoop.mcuFaultText(0x0009)=="上电锁定、控制指令超时")
        check(NavigationLoop.mcuFaultText(0x8000).contains("未知故障位 0x8000"))
    }
    test("Odometry / gyro yaw rate replaces slipping wheel rotation") {
        val k=MecanumKinematics(0.4)
        val wheels=Odometry(1000.0,k); val gyro=Odometry(1000.0,k)
        fun same(t:Long)=longArrayOf(t,t,t,t)
        wheels.feed(same(0),0); gyro.feed(same(0),0,0.0)
        // Wheels report a left turn (rollers slipping) while the body actually drives straight.
        for(i in 1..10) {
            val turn=longArrayOf(100L*i-20L*i,100L*i+20L*i,100L*i-20L*i,100L*i+20L*i)
            wheels.feed(turn,100L*i); gyro.feed(turn,100L*i,0.0)
        }
        check(abs(wheels.latest!!.yaw)>0.4) { "fixture should turn on wheels alone" }
        check(abs(gyro.latest!!.yaw)<1e-9 && abs(gyro.latest!!.x-1.0)<1e-9) { "gyro ignored: ${gyro.latest}" }
        // A gap over 200 ms falls back to the wheels for that interval.
        val gap=Odometry(1000.0,k); gap.feed(same(0),0,0.5); gap.feed(longArrayOf(-20,20,-20,20),500,0.5)
        near(gap.latest!!.yaw,(20+20+20+20)/1000.0/(4*0.4),"wheel yaw after gap")
    }
    test("SlipMonitor / stuck, slipping and turning on the spot") {
        val m=SlipMonitor()
        for(i in 0..20) m.add(100L*i,Pose2(0.0,0.0,0.0),Pose2(0.01*i,0.0,0.0),1)
        check(m.stuck) { "wheels moved 0.2 m, body did not" }
        m.reset()
        for(i in 0..40) m.add(100L*i,Pose2(0.007*i,0.0,0.0),Pose2(0.01*i,0.0,0.0),1)
        check(!m.stuck && abs(m.ratio!!-0.7)<1e-9) { "ratio ${m.ratio}" }
        m.reset()
        for(i in 0..40) m.add(100L*i,Pose2(0.0,0.0,0.05*i),Pose2(0.0,0.0,0.07*i),1)
        check(!m.stuck && m.ratio==null) { "turning on the spot looked like slip" }
        // A new odometry epoch restarts the window.
        for(i in 0..20) m.add(100L*i,Pose2(0.0,0.0,0.0),Pose2(0.01*i,0.0,0.0),if(i<15) 1 else 2)
        check(!m.stuck)
    }
    test("ClosedLoop / stuck in soft ground: wheels spin, car locks with a clear reason") {
        val h=SimHarness(navMap(),Pose2(1.5,1.4,0.0)); h.run(600); check(h.nav.clearFaults())
        h.nav.selectTarget(Vec2(8.5,1.4)); check(h.nav.plan(null,h.nowMs)); check(h.nav.start(h.nowMs))
        check(h.run(5000) { h.nav.state==NavState.RUNNING }); h.run(3000)
        h.plant.traction=0.6; h.run(6000)
        check(h.nav.state==NavState.RUNNING) { "60% grip should not stop the car: ${h.nav.reason}" }
        val r=h.nav.snapshot(h.nowMs).slipRatio
        check(r!=null && r in 0.5..0.7) { "slip ratio $r" }
        h.plant.traction=0.0; val t0=h.nowMs
        check(h.run(5000) { h.nav.state==NavState.LOCKED }) { "never noticed being stuck" }
        check(h.nav.reason.contains("空转") && h.nowMs-t0<=2500) { "${h.nowMs-t0} ms: ${h.nav.reason}" }
    }
    fun ramp(slopeRad:Double):SimHarness {
        val h=SimHarness(simPlaygroundMap(),Pose2(5.0,5.0,0.0),NavConfig(gnss=simPlaygroundGnss()))
        // Ramp up toward +x between x=15 and x=20.
        h.terrain={ p -> (if(p.x in 15.0..20.0) slopeRad else 0.0) to 0.0 }
        h.run(600); check(h.nav.clearFaults()) { h.nav.reason }
        h.nav.selectTarget(Vec2(30.0,5.0),0.0); check(h.nav.plan(null,h.nowMs)) { h.nav.reason }; check(h.nav.start(h.nowMs))
        return h
    }
    test("ClosedLoop / gentle 5 degree ramp: creeps across at the slope speed, arrives") {
        val h=ramp(5*PI/180); var onRamp=0.0
        val done=h.run(900_000) {
            check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }
            if(h.plant.pose.x in 15.6..19.4) onRamp=max(onRamp,hypot(h.plant.linear,h.plant.lateral))
            h.nav.state==NavState.ARRIVED
        }
        check(done) { h.nav.reason }
        check(onRamp in 0.03..0.05+1e-6) { "speed on the ramp $onRamp" }
    }
    test("ClosedLoop / 9 degree ramp: the Pi locks before the MCU's 10 degree limit") {
        val h=ramp(9*PI/180)
        check(h.run(900_000) { h.nav.state==NavState.LOCKED || h.nav.state==NavState.ARRIVED }) { "timeout" }
        check(h.nav.state==NavState.LOCKED && h.nav.reason.contains("倾斜")) { h.nav.reason }
        check(h.plant.pose.x in 14.5..16.0) { "locked at ${h.plant.pose}" }
        check(h.mcu.faults and 0x4000==0) { "MCU tilt latch fired first" }
    }
    test("ClosedLoop / IMU lost while running locks; start refused while tipped") {
        val h=ramp(0.0)
        check(h.run(5000) { h.nav.state==NavState.RUNNING }) { h.nav.reason }
        h.mcu.imuValid=false
        check(h.run(1000) { h.nav.state==NavState.LOCKED } && h.nav.reason.contains("姿态")) { h.nav.reason }
        val t=SimHarness(simPlaygroundMap(),Pose2(5.0,5.0,0.0),NavConfig(gnss=simPlaygroundGnss()))
        t.terrain={ 0.0 to 0.14 }
        t.run(600); check(t.nav.clearFaults())
        t.nav.selectTarget(Vec2(10.0,5.0)); check(t.nav.plan(null,t.nowMs)); check(t.nav.start(t.nowMs))
        t.run(1000)
        check(t.nav.state==NavState.LOCKED && t.nav.reason.contains("启动失败") && t.nav.reason.contains("倾斜")) { t.nav.reason }
    }
}
