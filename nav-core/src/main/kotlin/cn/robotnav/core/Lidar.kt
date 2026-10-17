package cn.robotnav.core

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

/**
 * LDROBOT LD19 (same packet as LD06), UART 230400 8N1, per the vendor development manual:
 *   0x54, 0x2C (type 1, 12 points), speed u16 deg/s, start angle u16 (0.01 deg),
 *   12 x {distance u16 mm, intensity u8}, end angle u16 (0.01 deg), timestamp u16 ms (wraps at 30000),
 *   CRC-8 (poly 0x4D, init 0, MSB first) over the preceding 46 bytes. All little-endian.
 * Must be confirmed against a byte dump from the delivered unit before G1 (angle direction included).
 */
data class Ld19Point(val angleDeg:Double,val distanceMm:Int,val intensity:Int)
data class Ld19Packet(val speedDegPerS:Int,val startAngleDeg:Double,val endAngleDeg:Double,val timestampMs:Int,val points:List<Ld19Point>)

object Ld19 {
    const val HEADER=0x54; const val VER_LEN=0x2C; const val POINTS=12; const val PACKET_SIZE=47
    /** A packet spans about 8.6 deg at 10 Hz; anything wider is treated as corrupt. */
    const val MAX_PACKET_SPAN_CDEG=4500
    private val table=IntArray(256) { i ->
        var c=i; repeat(8) { c=if(c and 0x80!=0) ((c shl 1) xor 0x4d) and 0xff else (c shl 1) and 0xff }; c
    }
    fun crc8(data:ByteArray,start:Int=0,end:Int=data.size):Int {
        var crc=0
        for(i in start until end) crc=table[(crc xor (data[i].toInt() and 0xff)) and 0xff]
        return crc
    }
    private fun u16(b:ByteArray,o:Int)=(b[o].toInt() and 0xff) or ((b[o+1].toInt() and 0xff) shl 8)
    /** Decodes one packet at offset, or null when the header, CRC or angles are invalid. */
    fun decode(b:ByteArray,offset:Int=0):Ld19Packet? {
        if(offset<0 || b.size-offset<PACKET_SIZE) return null
        if(b[offset].toInt() and 0xff!=HEADER || b[offset+1].toInt() and 0xff!=VER_LEN) return null
        if(crc8(b,offset,offset+PACKET_SIZE-1)!=(b[offset+PACKET_SIZE-1].toInt() and 0xff)) return null
        val start=u16(b,offset+4); val end=u16(b,offset+42)
        if(start>=36000 || end>=36000) return null
        val span=(end-start+36000)%36000
        if(span>MAX_PACKET_SPAN_CDEG) return null
        val step=span/(POINTS-1.0)
        val points=(0 until POINTS).map { i ->
            val o=offset+6+3*i
            Ld19Point(((start+step*i)%36000)/100.0,u16(b,o),b[o+2].toInt() and 0xff)
        }
        return Ld19Packet(u16(b,offset+2),start/100.0,end/100.0,u16(b,offset+44),points)
    }
    /** Builds a packet (simulator and tests). Angles in centidegrees, 12 (distance mm, intensity) pairs. */
    fun encode(speedDegPerS:Int,startCdeg:Int,endCdeg:Int,timestampMs:Int,points:List<Pair<Int,Int>>):ByteArray {
        require(points.size==POINTS && startCdeg in 0 until 36000 && endCdeg in 0 until 36000)
        val b=ByteArray(PACKET_SIZE)
        fun put(o:Int,v:Int) { b[o]=v.toByte(); b[o+1]=(v shr 8).toByte() }
        b[0]=HEADER.toByte(); b[1]=VER_LEN.toByte(); put(2,speedDegPerS); put(4,startCdeg)
        points.forEachIndexed { i,(d,q) -> put(6+3*i,d); b[8+3*i]=q.toByte() }
        put(42,endCdeg); put(44,timestampMs); b[46]=crc8(b,0,46).toByte()
        return b
    }
}

/** Bounded byte-stream parser: resynchronises on the header after noise, partial packets or bad CRC. */
class Ld19Parser {
    private val buffer=ByteArray(Ld19.PACKET_SIZE*2); private var used=0
    var packets=0L; private set
    var crcErrors=0L; private set
    fun reset() { used=0 }
    fun feed(bytes:ByteArray):List<Ld19Packet> {
        val out=ArrayList<Ld19Packet>()
        for(byte in bytes) {
            buffer[used++]=byte
            while(used>0) {
                if(buffer[0].toInt() and 0xff!=Ld19.HEADER) { drop(1); continue }
                if(used>=2 && buffer[1].toInt() and 0xff!=Ld19.VER_LEN) { drop(1); continue }
                if(used<Ld19.PACKET_SIZE) break
                val p=Ld19.decode(buffer,0)
                if(p==null) { crcErrors++; drop(1); continue }
                packets++; out.add(p); drop(Ld19.PACKET_SIZE)
            }
        }
        return out
    }
    private fun drop(n:Int) { buffer.copyInto(buffer,0,n,used); used-=n }
}

/**
 * Where the lidar sits on the body and how its angles map to the body frame (x forward, y left).
 * clockwise = the sensor's angle grows clockwise seen from above (LD19 default); yawRad = body heading of
 * the sensor's 0 deg mark. Readings with intensity below minIntensity, outside the range window, or deep
 * inside the footprint (the robot's own stand, base and screen) are discarded.
 */
data class LidarMount(val x:Double=0.0,val y:Double=0.0,val yawRad:Double=0.0,val clockwise:Boolean=true,
    val minRangeM:Double=0.05,val maxRangeM:Double=12.0,val minIntensity:Int=10,val selfMaskInsetM:Double=0.03) {
    init { require(minRangeM>0 && maxRangeM>minRangeM && minIntensity in 0..255 && selfMaskInsetM>=0) }
    fun toBody(angleDeg:Double,rangeM:Double):Vec2 {
        val a=(if(clockwise) -angleDeg else angleDeg)*PI/180+yawRad
        return Vec2(x+rangeM*cos(a),y+rangeM*sin(a))
    }
}

/**
 * Groups packets into full rotations and hands NavigationLoop a LidarScan. A rotation that is incomplete
 * (lost packets leave a blind sector), spins outside the speed band or has a long gap is dropped, never
 * passed on: the policy then sees stale lidar and stops, which is the safe reading of "no data".
 */
class Ld19ScanAssembler(val mount:LidarMount,val robot:RobotGeometry,val minCoverageDeg:Double=340.0,
    val speedBandDegPerS:IntRange=1800..4680,val maxPacketGapMs:Long=40) {
    private val points=ArrayList<Vec2>(); private var coverage=0.0
    private var firstMs=-1L; private var lastMs=-1L; private var lastStart=-1.0; private var broken=false
    var scans=0L; private set
    var droppedScans=0L; private set
    var lastSpeedDegPerS=0; private set
    var lastDropReason:String?=null; private set
    fun reset() { points.clear(); coverage=0.0; firstMs=-1; lastMs=-1; lastStart=-1.0; broken=false }
    private fun selfHit(p:Vec2):Boolean {
        val depth=min(min(robot.frontX-p.x,p.x-robot.rearX),robot.halfWidth-kotlin.math.abs(p.y))
        return depth>mount.selfMaskInsetM
    }
    fun accept(packet:Ld19Packet,receivedMs:Long):LidarScan? {
        var finished:LidarScan?=null
        if(lastStart>=0 && packet.startAngleDeg<lastStart) finished=finish()
        if(firstMs<0) firstMs=receivedMs
        if(lastMs>=0 && (receivedMs<lastMs || receivedMs-lastMs>maxPacketGapMs)) { broken=true; lastDropReason="雷达数据包间隔异常" }
        if(packet.speedDegPerS !in speedBandDegPerS) { broken=true; lastDropReason="雷达转速异常：${packet.speedDegPerS}°/s" }
        lastMs=receivedMs; lastStart=packet.startAngleDeg; lastSpeedDegPerS=packet.speedDegPerS
        // 12 points span 11 steps; the packet also owns the step up to the next packet.
        coverage+=(packet.endAngleDeg-packet.startAngleDeg+360)%360*Ld19.POINTS/(Ld19.POINTS-1.0)
        for(p in packet.points) {
            val r=p.distanceMm/1000.0
            if(p.distanceMm==0 || p.intensity<mount.minIntensity || r<mount.minRangeM || r>mount.maxRangeM) continue
            val body=mount.toBody(p.angleDeg,r)
            if(!selfHit(body)) points.add(body)
        }
        return finished
    }
    private fun finish():LidarScan? {
        val ok=!broken && coverage>=minCoverageDeg
        if(!broken && !ok) lastDropReason="雷达一圈不完整：${"%.0f".format(coverage)}°"
        val scan=if(ok) LidarScan(points.toList(),firstMs) else null
        if(ok) scans++ else droppedScans++
        points.clear(); coverage=0.0; firstMs=-1; broken=false
        return scan
    }
}

/** Serial bytes in, complete scans out; receivedMs is the host clock when the bytes arrived. */
class Ld19Driver(mount:LidarMount,robot:RobotGeometry) {
    val parser=Ld19Parser()
    val assembler=Ld19ScanAssembler(mount,robot)
    fun feed(bytes:ByteArray,receivedMs:Long):List<LidarScan> =
        parser.feed(bytes).mapNotNull { assembler.accept(it,receivedMs) }
    fun reset() { parser.reset(); assembler.reset() }
}
