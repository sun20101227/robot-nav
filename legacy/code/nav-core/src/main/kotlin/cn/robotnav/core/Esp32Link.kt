package cn.robotnav.core

import kotlin.math.abs
import kotlin.math.hypot

/** Byte pipe to the MCU (USB serial on Android, an in-process simulator on the PC). */
fun interface SerialTransport { fun write(bytes:ByteArray):Boolean }

/**
 * Pi side of protocol v2 (docs/protocol-v2.md). The MCU owns the session: the link adopts it from STATUS and never
 * invents one. A new session (MCU reboot or reconnect) is reported so the caller can stay locked.
 */
class Esp32Link(private val transport:SerialTransport,private val robot:RobotGeometry,val statusFreshnessMs:Long=200) {
    private val parser=FrameParser()
    var session:Long?=null; private set
    private var nextSequence=0L
    private var lastStatusSequence=-1L
    var lastStatus:StatusFrame?=null; private set
    var lastStatusMs=-1L; private set
    /** Increments on every adopted/lost session; consumers compare it to detect a reconnect. */
    var sessionEpoch=0; private set
    var lastError:String?=null; private set

    fun feed(bytes:ByteArray,nowMs:Long):List<StatusFrame> {
        val out=mutableListOf<StatusFrame>()
        for(frame in parser.feed(bytes)) {
            val status=StatusFrame.decode(frame) ?: continue
            if(status.session!=session) {
                session=status.session; nextSequence=0; lastStatusSequence=-1; sessionEpoch++
            }
            if(status.sequence<=lastStatusSequence) continue // replayed or reordered report
            lastStatusSequence=status.sequence; lastStatus=status; lastStatusMs=nowMs; out.add(status)
        }
        return out
    }
    fun disconnect() { session=null; lastStatus=null; lastStatusMs=-1; parser.reset(); sessionEpoch++ }
    fun statusFresh(nowMs:Long):Boolean { val s=lastStatus; return s!=null && nowMs>=lastStatusMs && nowMs-lastStatusMs<statusFreshnessMs }

    private fun send(type:Int,payload:ByteArray=byteArrayOf()):Boolean {
        val s=session ?: run { lastError="尚未收到下位机状态，无会话"; return false }
        if(nextSequence>0xffffffffL) { lastError="会话序号耗尽，需要下位机新会话"; return false }
        val frame=WireFrame(type,nextSequence++,s,payload)
        val ok=transport.write(WireProtocol.encode(frame))
        if(!ok) lastError="串口写入失败"
        return ok
    }
    fun sendStop()=send(WireProtocol.STOP)
    fun sendArm()=send(WireProtocol.ARM_REQUEST)
    fun sendClear()=send(WireProtocol.CLEAR_REQUEST)
    fun sendStart()=send(WireProtocol.START_REQUEST)
    fun sendVelocity(command:MotionCommand):Boolean {
        val (vx,vy,w)=quantize(command,robot)
        val s=session ?: run { lastError="尚未收到下位机状态，无会话"; return false }
        if(nextSequence>0xffffffffL) { lastError="会话序号耗尽，需要下位机新会话"; return false }
        val ok=transport.write(WireProtocol.encode(WireProtocol.velocity(nextSequence++,s,vx,vy,w)))
        if(!ok) lastError="串口写入失败"
        return ok
    }
    companion object {
        /** Every component is truncated toward zero (never faster than asked); the result obeys the envelope. */
        fun quantize(command:MotionCommand,robot:RobotGeometry):Triple<Int,Int,Int> {
            val cap=(robot.maxEnvelopeSpeedMps*1000).toInt()
            val vx=(command.linearMps*1000).toInt().coerceIn(-cap,cap)
            val vy=(command.lateralMps*1000).toInt().coerceIn(-cap,cap)
            val w=(command.angularRadps*1000).toInt().coerceIn(-WireProtocol.MAX_ANGULAR_MRADPS,WireProtocol.MAX_ANGULAR_MRADPS)
            check(hypot(vx.toDouble(),vy.toDouble())+abs(w)/1000.0*robot.envelopeRadiusM*1000<=robot.maxEnvelopeSpeedMps*1000+1e-6) { "量化后超出外廓速度" }
            return Triple(vx,vy,w)
        }
    }
}
