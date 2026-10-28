package cn.robotnav.core

/**
 * USB serial protocol v2 (docs/protocol-v2.md, four mecanum wheels); CRC detects corruption, not malicious
 * peers. VELOCITY carries vx, vy (mm/s, each -150..150) and omega (mrad/s, -300..300) about the body centre;
 * STATUS (MCU -> Pi, 48 bytes) reports 8 clearances, bumpers, 4 wheel encoders and IMU attitude. CLEAR/START are only
 * requests: the MCU decides whether to accept them. v1/v1.1 (two-wheel) frames are rejected.
 */
data class WireFrame(val type:Int,val sequence:Long,val session:Long,val payload:ByteArray=byteArrayOf())
object WireProtocol {
    const val VERSION=2; const val MAX_PAYLOAD=48
    const val STOP=1; const val ARM_REQUEST=2; const val VELOCITY=3; const val STATUS=4
    const val CLEAR_REQUEST=5; const val START_REQUEST=6
    const val VELOCITY_SIZE=6; const val STATUS_SIZE=48
    const val MAX_AXIS_MMPS=150; const val MAX_ANGULAR_MRADPS=300
    /** Ultrasonic order: FL, FR, RF, RR, BR, BL, LB, LF (front edge, right side, back edge, left side). */
    const val ULTRASONIC_COUNT=8
    /** Wheel/encoder order: FL, FR, RL, RR. */
    const val WHEEL_COUNT=4
    fun crc(data:ByteArray,start:Int=0,end:Int=data.size):Int {
        var crc=0xffff
        for(i in start until end) {
            crc=crc xor ((data[i].toInt() and 255) shl 8)
            repeat(8) { crc=if(crc and 0x8000!=0) (crc shl 1) xor 0x1021 else crc shl 1; crc=crc and 65535 }
        }
        return crc
    }
    private fun put(dst:ByteArray,offset:Int,value:Long,size:Int) { repeat(size) { dst[offset+it]=(value ushr (8*it)).toByte() } }
    private fun get(src:ByteArray,offset:Int,size:Int):Long {
        var n=0L; repeat(size) { n=n or ((src[offset+it].toLong() and 255) shl (8*it)) }; return n
    }
    /** Header-level acceptance shared by decode and the stream parser. */
    fun supportedHeader(type:Int,length:Int):Boolean = when(type) {
        STOP,ARM_REQUEST,CLEAR_REQUEST,START_REQUEST -> length==0
        VELOCITY -> length==VELOCITY_SIZE
        STATUS -> length==STATUS_SIZE
        else -> false
    }
    private fun valid(f:WireFrame):Boolean = f.sequence in 0..0xffffffffL && f.session in 1..0xffffffffL &&
        supportedHeader(f.type,f.payload.size)
    fun encode(frame:WireFrame):ByteArray {
        require(valid(frame)) { "Invalid/reserved frame" }
        val p=frame.payload; val b=ByteArray(16+p.size)
        b[0]=0xa5.toByte(); b[1]=0x5a; b[2]=VERSION.toByte(); b[3]=frame.type.toByte()
        put(b,4,p.size.toLong(),2); put(b,6,frame.sequence,4); put(b,10,frame.session,4)
        p.copyInto(b,14); put(b,b.size-2,crc(b,2,b.size-2).toLong(),2); return b
    }
    fun decode(b:ByteArray):WireFrame? {
        if(b.size<16 || b[0]!=0xa5.toByte() || b[1]!=0x5a.toByte() || b[2]!=VERSION.toByte()) return null
        val length=get(b,4,2).toInt()
        if(length>MAX_PAYLOAD || b.size!=length+16 || crc(b,2,b.size-2)!=get(b,b.size-2,2).toInt()) return null
        val f=WireFrame(b[3].toInt() and 255,get(b,6,4),get(b,10,4),b.copyOfRange(14,b.size-2))
        return f.takeIf { valid(it) }
    }
    private fun axisOk(vx:Int,vy:Int,w:Int)= vx in -MAX_AXIS_MMPS..MAX_AXIS_MMPS && vy in -MAX_AXIS_MMPS..MAX_AXIS_MMPS &&
        w in -MAX_ANGULAR_MRADPS..MAX_ANGULAR_MRADPS
    fun velocity(sequence:Long,session:Long,vxMmps:Int,vyMmps:Int,angularMradps:Int):WireFrame {
        require(axisOk(vxMmps,vyMmps,angularMradps))
        val p=ByteArray(VELOCITY_SIZE); put(p,0,vxMmps.toLong(),2); put(p,2,vyMmps.toLong(),2); put(p,4,angularMradps.toLong(),2)
        return WireFrame(VELOCITY,sequence,session,p)
    }
    fun command(frame:WireFrame):MotionCommand? {
        if(frame.type!=VELOCITY || !valid(frame)) return null
        val vx=get(frame.payload,0,2).toShort().toInt(); val vy=get(frame.payload,2,2).toShort().toInt()
        val w=get(frame.payload,4,2).toShort().toInt()
        if(!axisOk(vx,vy,w)) return null
        return MotionCommand(vx/1000.0,w/1000.0,vy/1000.0)
    }
}
/** Bounded sliding parser, resynchronizes after noise/bad CRC/invalid length. */
class FrameParser {
    private val buffer=ArrayList<Byte>(16+WireProtocol.MAX_PAYLOAD)
    fun reset()=buffer.clear()
    fun feed(bytes:ByteArray):List<WireFrame> {
        val frames=mutableListOf<WireFrame>()
        for(b in bytes) {
            buffer.add(b)
            while(buffer.size>=2) {
                if(buffer[0]!=0xa5.toByte() || buffer[1]!=0x5a.toByte()) { buffer.removeAt(0); continue }
                if(buffer.size<6) break
                val length=(buffer[4].toInt() and 255) or ((buffer[5].toInt() and 255) shl 8)
                val type=buffer[3].toInt() and 255
                if(buffer[2]!=WireProtocol.VERSION.toByte() || length>WireProtocol.MAX_PAYLOAD ||
                    !WireProtocol.supportedHeader(type,length)) { buffer.removeAt(0); continue }
                val total=16+length
                if(buffer.size<total) break
                val frame=WireProtocol.decode(buffer.take(total).toByteArray())
                if(frame==null) buffer.removeAt(0) else { frames.add(frame); repeat(total){buffer.removeAt(0)} }
            }
        }
        return frames
    }
}

/** MCU state reported in STATUS (protocol v2). Flags and faults are bit sets defined in docs/protocol-v2.md. */
data class StatusFrame(val session:Long,val sequence:Long,val state:Int,val flags:Int,val faults:Int,
    val rangesMm:IntArray,val validMask:Int,val bumperMask:Int,val encoders:LongArray,val mcuMs:Long,
    /** IMU attitude (only meaningful with FLAG_IMU_VALID): pitch nose-up +, roll left-side-up +, yaw rate CCW +. */
    val pitchMrad:Int=0,val rollMrad:Int=0,val yawRateMradps:Int=0) {
    init {
        require(state in 0..255 && flags in 0..255 && faults in 0..65535 && validMask in 0..255 && bumperMask in 0..255)
        require(rangesMm.size==WireProtocol.ULTRASONIC_COUNT && rangesMm.all { it in 0..65535 } && mcuMs in 0..0xffffffffL)
        require(encoders.size==WireProtocol.WHEEL_COUNT && encoders.all { it in Int.MIN_VALUE..Int.MAX_VALUE })
        require(listOf(pitchMrad,rollMrad,yawRateMradps).all { it in Short.MIN_VALUE..Short.MAX_VALUE })
    }
    val locked get()= state==STATE_LOCKED
    val idle get()= state==STATE_IDLE
    val armed get()= state==STATE_ARMED
    val running get()= state==STATE_RUNNING
    fun flag(bit:Int)= flags and bit!=0
    fun rangeValid(i:Int)= validMask and (1 shl i)!=0
    val allRangesValid get()= validMask==(1 shl WireProtocol.ULTRASONIC_COUNT)-1
    val imuValid get()= flag(FLAG_IMU_VALID)
    /** Larger of |pitch| and |roll| in radians. */
    val tiltRad get()= maxOf(kotlin.math.abs(pitchMrad),kotlin.math.abs(rollMrad))/1000.0
    override fun equals(other:Any?)= other is StatusFrame && session==other.session && sequence==other.sequence &&
        state==other.state && flags==other.flags && faults==other.faults && rangesMm.contentEquals(other.rangesMm) &&
        validMask==other.validMask && bumperMask==other.bumperMask && encoders.contentEquals(other.encoders) && mcuMs==other.mcuMs &&
        pitchMrad==other.pitchMrad && rollMrad==other.rollMrad && yawRateMradps==other.yawRateMradps
    override fun hashCode()= (session*31+sequence).hashCode()
    companion object {
        /** LOCKED = latched; IDLE = cleared but disarmed; ARMED = waiting for START; RUNNING = may move. */
        const val STATE_LOCKED=0; const val STATE_IDLE=1; const val STATE_ARMED=2; const val STATE_RUNNING=3
        const val FLAG_REMOTE_START_KEY=1; const val FLAG_ESTOP_RX_ONLINE=2; const val FLAG_ESTOP_RELEASED=4
        const val FLAG_DRIVE_FAULT=8; const val FLAG_HAL_READY=16; const val FLAG_IMU_VALID=32
        const val ENC_FL=0; const val ENC_FR=1; const val ENC_RL=2; const val ENC_RR=3
        fun encode(s:StatusFrame):WireFrame {
            val p=ByteArray(WireProtocol.STATUS_SIZE)
            fun put(o:Int,v:Long,n:Int) { repeat(n) { p[o+it]=(v ushr (8*it)).toByte() } }
            put(0,s.state.toLong(),1); put(1,s.flags.toLong(),1); put(2,s.faults.toLong(),2)
            s.rangesMm.forEachIndexed { i,r -> put(4+2*i,r.toLong(),2) }
            put(20,s.validMask.toLong(),1); put(21,s.bumperMask.toLong(),1)
            s.encoders.forEachIndexed { i,e -> put(22+4*i,e,4) }
            put(38,s.mcuMs,4); put(42,s.pitchMrad.toLong(),2); put(44,s.rollMrad.toLong(),2); put(46,s.yawRateMradps.toLong(),2)
            return WireFrame(WireProtocol.STATUS,s.sequence,s.session,p)
        }
        fun decode(f:WireFrame):StatusFrame? {
            if(f.type!=WireProtocol.STATUS || f.payload.size!=WireProtocol.STATUS_SIZE) return null
            val p=f.payload
            fun get(o:Int,n:Int):Long { var v=0L; repeat(n) { v=v or ((p[o+it].toLong() and 255) shl (8*it)) }; return v }
            val state=get(0,1).toInt()
            if(state !in 0..3) return null
            return StatusFrame(f.session,f.sequence,state,get(1,1).toInt(),get(2,2).toInt(),
                IntArray(WireProtocol.ULTRASONIC_COUNT) { get(4+2*it,2).toInt() },get(20,1).toInt(),get(21,1).toInt(),
                LongArray(WireProtocol.WHEEL_COUNT) { get(22+4*it,4).toInt().toLong() },get(38,4),
                get(42,2).toShort().toInt(),get(44,2).toShort().toInt(),get(46,2).toShort().toInt())
        }
    }
}
