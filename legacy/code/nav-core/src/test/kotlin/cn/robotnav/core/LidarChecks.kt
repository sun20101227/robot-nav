package cn.robotnav.core

/** Independent bitwise CRC-8 (poly 0x4D, init 0, MSB first), not the table used by Ld19. */
private fun bitwiseCrc8(b:ByteArray):Int {
    var c=0
    for(x in b) { c=c xor (x.toInt() and 0xff); repeat(8) { c=if(c and 0x80!=0) ((c shl 1) xor 0x4d) and 0xff else (c shl 1) and 0xff } }
    return c
}

internal fun Checks.lidarChecks() {
    val robot=RobotGeometry()
    val world=SimWorld(simHallMap()); val pose=Pose2(2.0,4.0,0.0)
    test("LD19 / CRC-8 matches the vendor table head and a bitwise oracle") {
        listOf(0x00,0x4d,0x9a,0xd7,0x79,0x34,0xe3,0xae).forEachIndexed { i,v ->
            check(Ld19.crc8(byteArrayOf(i.toByte()))==v) { "table[$i]" } }
        val r=kotlin.random.Random(11)
        repeat(200) { val b=ByteArray(46) { r.nextInt().toByte() }; check(Ld19.crc8(b)==bitwiseCrc8(b)) }
    }
    test("LD19 / roundtrip, interpolation and wrap across 0 deg") {
        val pts=(0 until 12).map { (1000+it) to (100+it) }
        val p=Ld19.decode(Ld19.encode(3600,35500,400,123,pts)) ?: error("rejected")
        near(p.startAngleDeg,355.0,"start"); near(p.endAngleDeg,4.0,"end")
        near(p.points[0].angleDeg,355.0,"first"); near(p.points[11].angleDeg,4.0,"last")
        near(p.points[7].angleDeg,(35500+900.0/11*7-36000)/100,"after wrap")
        check(p.points.map { it.distanceMm }==(1000..1011).toList() && p.points[3].intensity==103)
        check(p.speedDegPerS==3600 && p.timestampMs==123)
        val bad=Ld19.encode(3600,100,200,0,pts).also { it[10]=(it[10]+1).toByte() }
        check(Ld19.decode(bad)==null) { "bad CRC accepted" }
        check(Ld19.decode(Ld19.encode(3600,0,9000,0,pts))==null) { "90 deg packet accepted" }
        rejects("angle range") { Ld19.encode(3600,36000,0,0,pts) }
        check(Ld19.decode(Ld19.encode(3600,0,860,0,pts).copyOf(46))==null) { "short packet accepted" }
    }
    test("LD19 / stream parser resyncs after noise, splits and corruption") {
        val pts=List(12) { 500 to 50 }
        val a=Ld19.encode(3600,0,860,1,pts); val b=Ld19.encode(3600,947,1807,2,pts)
        val corrupt=a.copyOf().also { it[20]=(it[20].toInt() xor 1).toByte() }
        val stream=byteArrayOf(0x54,0x00,0x12,0x54,0x2c)+corrupt+a+b
        for(split in 0..stream.size) {
            val parser=Ld19Parser()
            val got=parser.feed(stream.copyOfRange(0,split))+parser.feed(stream.copyOfRange(split,stream.size))
            check(got.map { it.timestampMs }==listOf(1,2)) { "split $split gave ${got.map { it.timestampMs }}" }
            check(parser.crcErrors>=1)
        }
        val parser=Ld19Parser(); parser.feed(ByteArray(100_000) { if(it%2==0) 0x54 else 0x2c })
        check(parser.feed(a).lastOrNull()?.timestampMs==1) { "lost sync after long noise" }
    }
    test("LD19 / a full rotation becomes body-frame points (clockwise and counter-clockwise mounts)") {
        for(cw in listOf(true,false)) {
            val mount=LidarMount(0.2,0.0,clockwise=cw); val sim=SimLd19(mount); val drv=Ld19Driver(mount,robot)
            check(drv.feed(sim.rotation(world,pose),1000).isEmpty()) { "scan emitted before the turn completed" }
            val scans=drv.feed(sim.rotation(world,pose),1100)
            check(scans.size==1 && scans[0].capturedMs==1000L) { "scans ${scans.size}" }
            val pts=scans[0].bodyPoints
            check(pts.size==456) { "points ${pts.size}" }
            // Hall 10 x 8 m with a block from x=4.5; sensor at world (2.2, 4.0).
            for(e in listOf(Vec2(2.5,0.0),Vec2(0.2,-4.0),Vec2(0.2,4.0),Vec2(-2.0,0.0)))
                check(pts.any { it.distance(e)<0.002 }) { "cw=$cw missing $e" }
        }
    }
    test("LD19 / lost packets, wrong spin speed and long gaps drop the whole rotation") {
        val mount=LidarMount(0.2,0.0); val sim=SimLd19(mount); val drv=Ld19Driver(mount,robot)
        sim.feed(drv,sim.rotation(world,pose),1000)
        sim.dropPackets=setOf(5,6,7)
        check(sim.feed(drv,sim.rotation(world,pose),1100).size==1) { "clean rotation lost: ${drv.assembler.lastDropReason}" }
        sim.dropPackets=emptySet()
        check(sim.feed(drv,sim.rotation(world,pose),1200).isEmpty()) { "rotation with a blind sector passed" }
        check(drv.assembler.droppedScans==1L && drv.assembler.lastDropReason!!.contains("不完整")) { "${drv.assembler.lastDropReason}" }
        val slow=SimLd19(mount,speedDegPerS=1000); val d2=Ld19Driver(mount,robot)
        slow.feed(d2,slow.rotation(world,pose),0)
        check(slow.feed(d2,slow.rotation(world,pose),360).isEmpty() && d2.assembler.lastDropReason!!.contains("转速")) { "slow spin accepted" }
        val d3=Ld19Driver(mount,robot); val r1=sim.rotation(world,pose)
        d3.feed(r1.copyOfRange(0,19*Ld19.PACKET_SIZE),0); d3.feed(r1.copyOfRange(19*Ld19.PACKET_SIZE,r1.size),60)
        check(sim.feed(d3,sim.rotation(world,pose),160).isEmpty() && d3.assembler.lastDropReason!!.contains("间隔")) { "gap accepted" }
        // The same stream with even spacing is accepted: the gap rule is about real data loss only.
        val d4=Ld19Driver(mount,robot); sim.feed(d4,sim.rotation(world,pose),100)
        check(sim.feed(d4,sim.rotation(world,pose),200).size==1) { "evenly spaced rotation dropped: ${d4.assembler.lastDropReason}" }
    }
    test("LD19 / zero, weak, out-of-range and self-hit readings are discarded") {
        val mount=LidarMount(0.2,0.0); val asm=Ld19ScanAssembler(mount,robot,minCoverageDeg=0.0)
        // 0.1 m from a mount 0.2 m ahead of centre lands inside the 0.35 m front edge: the robot itself.
        val readings=listOf(0 to 200,1500 to 5,30 to 200,13000 to 200,100 to 200,1500 to 200)+List(6) { 2000 to 200 }
        check(asm.accept(Ld19.decode(Ld19.encode(3600,1000,1860,0,readings))!!,0)==null)
        val scan=asm.accept(Ld19.decode(Ld19.encode(3600,0,860,0,readings))!!,5) ?: error("not emitted")
        check(scan.bodyPoints.size==7) { "kept ${scan.bodyPoints.size}" }
        check(scan.bodyPoints.all { robot.bodyDistance(it)>0.5 })
    }
    test("ClosedLoop / LD19 byte path: plan, start, detour and arrive") {
        val h=SimHarness(simHallMap(),Pose2(1.5,4.0,0.0),lidarViaLd19=true)
        h.run(600); check(h.nav.clearFaults()) { h.nav.reason }
        h.nav.selectTarget(Vec2(8.5,4.0))
        check(h.nav.plan(null,h.nowMs)) { h.nav.reason }
        check(h.nav.start(h.nowMs)) { h.nav.reason }
        val done=h.run(240_000) { check(h.nav.state!=NavState.LOCKED) { "locked: ${h.nav.reason}" }; h.nav.state==NavState.ARRIVED }
        check(done) { "not arrived: ${h.nav.state} ${h.nav.reason}" }
        check(h.ld19Driver.assembler.scans>100 && h.ld19Driver.parser.crcErrors==0L) { "scans ${h.ld19Driver.assembler.scans}" }
    }
    test("ClosedLoop / LD19 byte path: an unmapped box ahead stops the car before contact") {
        val h=SimHarness(simHallMap(),Pose2(1.5,1.4,0.0),lidarViaLd19=true)
        h.run(600); check(h.nav.clearFaults())
        h.nav.selectTarget(Vec2(8.5,1.4)); check(h.nav.plan(null,h.nowMs)) { h.nav.reason }; check(h.nav.start(h.nowMs))
        check(h.run(5000) { h.nav.state==NavState.RUNNING }) { h.nav.reason }
        h.world.unknown.add(listOf(Vec2(4.0,1.1),Vec2(4.3,1.1),Vec2(4.3,1.7),Vec2(4.0,1.7)))
        check(h.run(60_000) { h.nav.state==NavState.LOCKED }) { "never stopped: ${h.plant.pose}" }
        val gap=4.0-(h.plant.pose.x+robot.frontX)
        check(gap>0.3) { "stopped only ${"%.2f".format(gap)} m from the box: ${h.nav.reason}" }
    }
}
