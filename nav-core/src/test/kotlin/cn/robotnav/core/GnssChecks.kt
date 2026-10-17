package cn.robotnav.core

import kotlin.math.*

/** Independent reference: exact WGS84 geodetic -> ECEF -> local east/north at the origin. */
private fun enuReference(lat0:Double,lon0:Double,lat:Double,lon:Double):Vec2 {
    val a=6378137.0; val e2=6.69437999014e-3
    fun ecef(la:Double,lo:Double):DoubleArray {
        val p=la*PI/180; val l=lo*PI/180; val n=a/sqrt(1-e2*sin(p)*sin(p))
        return doubleArrayOf(n*cos(p)*cos(l),n*cos(p)*sin(l),n*(1-e2)*sin(p))
    }
    val o=ecef(lat0,lon0); val q=ecef(lat,lon); val d=DoubleArray(3) { q[it]-o[it] }
    val p=lat0*PI/180; val l=lon0*PI/180
    val east=-sin(l)*d[0]+cos(l)*d[1]
    val north=-sin(p)*cos(l)*d[0]-sin(p)*sin(l)*d[1]+cos(p)*d[2]
    return Vec2(east,north)
}

internal fun Checks.gnssChecks() {
    val map=simPlaygroundMap(); val cfg=simPlaygroundGnss()
    test("NMEA / canonical GGA example: checksum, fields, empty correction age") {
        val f=Nmea.fields("\$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47") ?: error("checksum rejected")
        val g=Nmea.gga(f)!!
        near(g.latDeg,48+7.038/60,"lat"); near(g.lonDeg,11+31.0/60,"lon")
        check(g.quality==1 && g.satellites==8 && g.correctionAgeS==null && abs(g.hdop-0.9)<1e-12 && abs(g.utcSeconds-(12*3600+35*60+19))<1e-9)
        check(Nmea.fields("\$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*48")==null) { "bad checksum accepted" }
        check(Nmea.fields("\$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,")==null) { "missing checksum accepted" }
        val south=Nmea.gga(Nmea.fields(Nmea.sentence("GNGGA,010203.00,3342.5000,S,07030.0000,W,4,20,0.7,10.0,M,0.0,M,1.2,0001"))!!)!!
        near(south.latDeg,-(33+42.5/60),"south"); near(south.lonDeg,-(70+30.0/60),"west"); check(south.correctionAgeS==1.2)
        check(Nmea.gga(Nmea.fields(Nmea.sentence("GNGGA,010203.00,3342.5000,X,07030.0000,W,4,20,0.7,10.0,M,0.0,M,1.2,0001"))!!)==null) { "bad hemisphere" }
        check(Nmea.gga(Nmea.fields(Nmea.sentence("GNGGA,010203.00,3360.5000,N,07030.0000,W,4,20,0.7,10.0,M,0.0,M,1.2,0001"))!!)==null) { "60 minutes" }
    }
    test("NMEA / THS and HDT headings") {
        check(Nmea.heading(Nmea.fields(Nmea.sentence("GNTHS,123.450,A"))!!)==GnssHeading(123.45,true))
        check(Nmea.heading(Nmea.fields(Nmea.sentence("GNTHS,123.450,V"))!!)!!.valid==false)
        check(Nmea.heading(Nmea.fields(Nmea.sentence("GPHDT,274.07,T"))!!)==GnssHeading(274.07,true))
        check(Nmea.heading(Nmea.fields(Nmea.sentence("GNTHS,361.0,A"))!!)==null)
    }
    test("LocalFrame / matches an exact ECEF-ENU reference within 5 mm over +/-500 m, and round-trips") {
        val f=SIM_PLAYGROUND_FRAME
        for((dx,dy) in listOf(0.0 to 0.0,40.0 to 30.0,-500.0 to 0.0,0.0 to 500.0,353.0 to -353.0)) {
            val (lat,lon)=f.toGeo(Vec2(dx,dy))
            val ref=enuReference(f.originLatDeg,f.originLonDeg,lat,lon)
            check(ref.distance(Vec2(dx,dy))<0.005) { "($dx,$dy) vs reference $ref" }
            check(f.toLocal(lat,lon).distance(Vec2(dx,dy))<1e-6) { "round trip ($dx,$dy)" }
        }
    }
    fun drive(truth:Pose2,sim:SimGnss=SimGnss(cfg,noiseM=0.0,headingNoiseDeg=0.0),at:Long=1000):Pair<GnssDriver,List<PoseObservation>> {
        val d=GnssDriver(cfg,map); var seq=0L
        return d to d.feed(sim.sentences(truth,at),at,1) { ++seq }
    }
    test("GnssDriver / RTK fixed: rotation centre and heading from the main antenna and baseline") {
        for(truth in listOf(Pose2(12.0,8.0,0.0),Pose2(12.0,8.0,PI/2),Pose2(3.0,25.0,-2.5))) {
            val (d,obs)=drive(truth)
            check(obs.size==1) { "no fix: ${d.rejection}" }
            val o=obs.single()
            check(o.pose.position.distance(truth.position)<0.002) { "pose ${o.pose} vs $truth" }
            check(abs(wrapAngle(o.pose.yaw-truth.yaw))<1e-4) { "yaw ${o.pose.yaw} vs ${truth.yaw}" }
            check(o.source==PoseSource.RTK && o.capturedMs==1000L-cfg.latencyMs && o.mapId==map.mapId && o.calibrationId==map.calibrationId)
        }
    }
    test("GnssDriver / anything but a fresh, well-conditioned RTK fixed solution is refused") {
        val truth=Pose2(12.0,8.0,0.3)
        val cases=listOf<Pair<(SimGnss)->Unit,String>>(
            { s:SimGnss -> s.quality=5 } to "浮点", { s:SimGnss -> s.quality=1 } to "非 RTK", { s:SimGnss -> s.quality=2 } to "非 RTK",
            { s:SimGnss -> s.satellites=7 } to "卫星数", { s:SimGnss -> s.hdop=2.5 } to "HDOP", { s:SimGnss -> s.correctionAgeS=12.0 } to "校正")
        for((setup,why) in cases) {
            val sim=SimGnss(cfg,noiseM=0.0); setup(sim)
            val (d,obs)=drive(truth,sim)
            check(obs.isEmpty() && d.rejection!!.contains(why)) { "$why: ${obs.size} ${d.rejection}" }
        }
        // GGA without heading, stale heading, invalid heading, corrupted and over-long lines.
        val bytes=String(SimGnss(cfg,noiseM=0.0).sentences(truth,1000),Charsets.US_ASCII)
        val (ths,gga)=bytes.trim().lines()
        var seq=0L
        val d=GnssDriver(cfg,map)
        check(d.feed((gga+"\r\n").toByteArray(),1000,1) { ++seq }.isEmpty() && d.rejection!!.contains("朝向"))
        check(d.feed((ths+"\r\n").toByteArray(),1000,1) { ++seq }.isEmpty())
        check(d.feed((gga+"\r\n").toByteArray(),1200,1) { ++seq }.isEmpty() && d.rejection!!.contains("朝向")) { "stale heading used" }
        check(d.feed((Nmea.sentence("GNTHS,10.0,V")+gga+"\r\n").toByteArray(),1300,1) { ++seq }.isEmpty() && d.rejection!!.contains("无效"))
        val corrupt=gga.replaceRange(20,21,if(gga[20]=='1') "2" else "1")
        check(d.feed((ths+"\r\n"+corrupt+"\r\n").toByteArray(),1400,1) { ++seq }.isEmpty() && d.badSentences>=1)
        check(d.feed(ByteArray(5000) { 'A'.code.toByte() }+"\r\n".toByteArray(),1500,1) { ++seq }.isEmpty())
        check(d.feed((ths+"\r\n"+gga+"\r\n").toByteArray(),1600,1) { ++seq }.size==1) { "did not recover: ${d.rejection}" }
    }
    test("GnssDriver / byte stream split at every position yields exactly one fix") {
        val sim=SimGnss(cfg,noiseM=0.0); val bytes=sim.sentences(Pose2(12.0,8.0,0.3),1000)
        for(split in 0..bytes.size) {
            val d=GnssDriver(cfg,map); var seq=0L
            val n=d.feed(bytes.copyOfRange(0,split),1000,1) { ++seq }.size+d.feed(bytes.copyOfRange(split,bytes.size),1000,1) { ++seq }.size
            check(n==1) { "split $split gave $n" }
        }
    }
    test("LocalizationGate / RTK observations skip image checks; tag observations keep them") {
        val gate=LocalizationGate(map).apply { resetSession(1) }
        val rtk=PoseObservation(1,1,1000,map.mapId,map.calibrationId,Pose2(5.0,5.0,0.0),0.0,0.0,20,true,PoseSource.RTK)
        check(gate.accept(rtk,1050)) { "${gate.rejection}" }
        check(!gate.accept(rtk.copy(sequence=2,capturedMs=1100,pose=Pose2(5.5,5.0,0.0)),1120) && gate.rejection=="定位跳变")
        check(!gate.accept(rtk.copy(sequence=3,source=PoseSource.TAG,capturedMs=1100),1120) && gate.rejection=="定位质量不足")
    }
    fun playground():SimHarness {
        val h=SimHarness(map,Pose2(5.0,5.0,0.0),NavConfig(gnss=cfg))
        h.run(600); check(h.nav.clearFaults()) { h.nav.reason }
        return h
    }
    test("ClosedLoop / playground on RTK only: plan, start, arrive (no tags on site)") {
        val h=playground()
        h.nav.selectTarget(Vec2(35.0,10.0),PI/2)
        check(h.nav.plan(null,h.nowMs)) { h.nav.reason }
        check(h.nav.start(h.nowMs)) { h.nav.reason }
        val done=h.run(600_000) { check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }; h.nav.state==NavState.ARRIVED }
        check(done) { "${h.nav.state} ${h.nav.reason}" }
        check(h.plant.pose.position.distance(Vec2(35.0,10.0))<0.1 && abs(wrapAngle(h.plant.pose.yaw-PI/2))<0.12) { "ended at ${h.plant.pose}" }
    }
    test("ClosedLoop / RTK falls back to float, loses corrections or goes silent: the car stops at once") {
        val faults=listOf<Pair<(SimHarness)->Unit,String>>({ h:SimHarness -> h.gnss!!.quality=5 } to "浮点",
            { h:SimHarness -> h.gnss!!.correctionAgeS=30.0 } to "校正",{ h:SimHarness -> h.gnssEnabled=false } to "定位")
        for((inject,why) in faults) {
            val h=playground()
            h.nav.selectTarget(Vec2(35.0,5.0)); check(h.nav.plan(null,h.nowMs)) { h.nav.reason }; check(h.nav.start(h.nowMs))
            check(h.run(5000) { h.nav.state==NavState.RUNNING }) { h.nav.reason }
            h.run(3000); inject(h); val t0=h.nowMs
            check(h.run(2000) { h.nav.state==NavState.LOCKED }) { "kept running after $why" }
            check(h.nowMs-t0<=450 && h.nav.reason.contains(why)) { "${h.nowMs-t0} ms: ${h.nav.reason}" }
        }
    }
}
