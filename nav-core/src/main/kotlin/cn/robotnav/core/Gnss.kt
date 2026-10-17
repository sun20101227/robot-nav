package cn.robotnav.core

import kotlin.math.*

/**
 * RTK GNSS localisation for the outdoor site (the playground). Indoors the car localises on AprilTags; outdoors a
 * dual-antenna RTK receiver gives position (main antenna) and heading (baseline), with corrections from a network
 * CORS service. Only an RTK FIXED solution is ever used; float, single, DGPS or dead-reckoning solutions stop the
 * car exactly like a lost tag does.
 *
 * Input is standard NMEA 0183 (any talker: GP/GN/GL/GB/GA): GGA (position, fix quality, satellites, HDOP,
 * correction age) and THS or HDT (true heading). Checksums are mandatory.
 */
enum class PoseSource { TAG, RTK }

data class GgaFix(val utcSeconds:Double,val latDeg:Double,val lonDeg:Double,val quality:Int,val satellites:Int,
    val hdop:Double,val altitudeM:Double,val correctionAgeS:Double?)
/** Heading in degrees clockwise from true north; valid=false for THS mode V (or anything not A). */
data class GnssHeading(val headingDeg:Double,val valid:Boolean)

object Nmea {
    const val MAX_LINE=120
    /** Validates "$...*hh" and returns the fields (talker+type first), or null. */
    fun fields(line:String):List<String>? {
        val t=line.trim()
        if(t.length<9 || t.length>MAX_LINE || t[0]!='$') return null
        val star=t.lastIndexOf('*'); if(star<0 || star!=t.length-3) return null
        val body=t.substring(1,star)
        val sum=t.substring(star+1).toIntOrNull(16) ?: return null
        if(body.fold(0) { acc,c -> acc xor c.code }!=sum) return null
        if(body.any { it.code<0x20 || it.code>0x7e }) return null
        return body.split(',')
    }
    fun checksum(body:String)="%02X".format(body.fold(0) { acc,c -> acc xor c.code })
    fun sentence(body:String)="$$body*${checksum(body)}\r\n"
    private fun angle(v:String,hemi:String,degDigits:Int):Double? {
        if(v.length<degDigits+2) return null
        val deg=v.substring(0,degDigits).toIntOrNull() ?: return null
        val min=v.substring(degDigits).toDoubleOrNull() ?: return null
        if(min<0 || min>=60) return null
        val a=deg+min/60
        return when(hemi) { "N","E" -> a; "S","W" -> -a; else -> null }
    }
    fun gga(f:List<String>):GgaFix? {
        if(f.size<15 || !f[0].endsWith("GGA") || f[0].length!=5) return null
        val time=f[1].takeIf { it.length>=6 }?.let { t ->
            val h=t.substring(0,2).toIntOrNull(); val m=t.substring(2,4).toIntOrNull(); val s=t.substring(4).toDoubleOrNull()
            if(h==null || m==null || s==null || h>23 || m>59 || s>=61) null else h*3600+m*60+s
        } ?: return null
        val quality=f[6].toIntOrNull() ?: return null
        if(quality==0) return GgaFix(time,Double.NaN,Double.NaN,0,0,Double.NaN,Double.NaN,null)
        val lat=angle(f[2],f[3],2) ?: return null; val lon=angle(f[4],f[5],3) ?: return null
        if(abs(lat)>90 || abs(lon)>180) return null
        return GgaFix(time,lat,lon,quality,f[7].toIntOrNull() ?: 0,f[8].toDoubleOrNull() ?: Double.NaN,
            f[9].toDoubleOrNull() ?: Double.NaN,f[13].toDoubleOrNull())
    }
    fun heading(f:List<String>):GnssHeading? {
        if(f[0].length!=5) return null
        return when {
            f[0].endsWith("THS") && f.size>=3 -> f[1].toDoubleOrNull()?.takeIf { it in 0.0..360.0 }?.let { GnssHeading(it%360,f[2]=="A") }
            f[0].endsWith("HDT") && f.size>=3 -> f[1].toDoubleOrNull()?.takeIf { it in 0.0..360.0 }?.let { GnssHeading(it%360,true) }
            else -> null
        }
    }
}

/**
 * Local metric frame for one site: x = east, y = north, origin at a surveyed point, on the WGS84 ellipsoid
 * surface (heights ignored). Exact east/north from ECEF; a plain "degrees times radius" shortcut would already
 * be 1.2 cm off 500 m east of the origin because parallels curve. toGeo inverts by iteration (sub-micrometre).
 */
data class LocalFrame(val originLatDeg:Double,val originLonDeg:Double) {
    init { require(abs(originLatDeg)<85 && abs(originLonDeg)<=180) }
    private val e2=6.69437999014e-3; private val a=6378137.0
    private val phi=originLatDeg*PI/180; private val lam=originLonDeg*PI/180
    private val origin=ecef(originLatDeg,originLonDeg)
    private val meridian=a*(1-e2)/(1-e2*sin(phi)*sin(phi)).pow(1.5)
    private val normal=a/sqrt(1-e2*sin(phi)*sin(phi))
    private fun ecef(latDeg:Double,lonDeg:Double):DoubleArray {
        val p=latDeg*PI/180; val l=lonDeg*PI/180; val n=a/sqrt(1-e2*sin(p)*sin(p))
        return doubleArrayOf(n*cos(p)*cos(l),n*cos(p)*sin(l),n*(1-e2)*sin(p))
    }
    fun toLocal(latDeg:Double,lonDeg:Double):Vec2 {
        val q=ecef(latDeg,lonDeg); val dx=q[0]-origin[0]; val dy=q[1]-origin[1]; val dz=q[2]-origin[2]
        return Vec2(-sin(lam)*dx+cos(lam)*dy,-sin(phi)*cos(lam)*dx-sin(phi)*sin(lam)*dy+cos(phi)*dz)
    }
    fun toGeo(p:Vec2):Pair<Double,Double> {
        var lat=originLatDeg+p.y/meridian*180/PI; var lon=originLonDeg+p.x/(normal*cos(phi))*180/PI
        repeat(4) {
            val e=toLocal(lat,lon)
            lat+=(p.y-e.y)/meridian*180/PI; lon+=(p.x-e.x)/(normal*cos(phi))*180/PI
        }
        return lat to lon
    }
}

/**
 * Receiver installation and acceptance rules. mainAntenna is the position antenna in the body frame (x forward,
 * y left, from the rotation centre); headingOffsetDeg is the baseline's direction relative to body +x (0 when
 * the second antenna is straight ahead of the main one, 90 when it is to the left). latencyMs is subtracted from
 * the arrival time as the fix's capture time.
 */
data class GnssConfig(val frame:LocalFrame,val mainAntenna:Vec2=Vec2(0.0,0.0),val headingOffsetDeg:Double=0.0,
    val minSatellites:Int=10,val maxHdop:Double=1.5,val maxCorrectionAgeS:Double=5.0,val headingMaxAgeMs:Long=150,
    val latencyMs:Long=50) {
    init { require(minSatellites in 4..60 && maxHdop>0 && maxCorrectionAgeS in 0.5..60.0 && headingMaxAgeMs in 20..1000 && latencyMs in 0..500) }
}

/** Serial bytes in, map-frame pose observations out; rejection says why the last fix was not usable. */
class GnssDriver(val config:GnssConfig,private val map:MapData) {
    private val line=StringBuilder()
    private var heading:GnssHeading?=null; private var headingMs=Long.MIN_VALUE/2
    var rejection:String?="尚无卫星定位"; private set
    var lastFix:GgaFix?=null; private set
    var badSentences=0L; private set
    fun reset() { line.setLength(0); heading=null; rejection="尚无卫星定位" }
    fun feed(bytes:ByteArray,receivedMs:Long,session:Long,nextSequence:()->Long):List<PoseObservation> {
        val out=ArrayList<PoseObservation>()
        for(b in bytes) {
            val c=(b.toInt() and 0xff).toChar()
            if(c=='$') line.setLength(0)
            if(c=='\n' || c=='\r') {
                if(line.isNotEmpty()) sentence(line.toString(),receivedMs,session,nextSequence)?.let { out.add(it) }
                line.setLength(0); continue
            }
            if(line.length>=Nmea.MAX_LINE) { line.setLength(0); badSentences++; continue }
            line.append(c)
        }
        return out
    }
    private fun sentence(text:String,receivedMs:Long,session:Long,nextSequence:()->Long):PoseObservation? {
        val f=Nmea.fields(text) ?: run { badSentences++; return null }
        Nmea.heading(f)?.let { heading=it; headingMs=receivedMs; return null }
        val fix=Nmea.gga(f) ?: return null
        lastFix=fix
        val reason=check(fix,receivedMs)
        if(reason!=null) { rejection=reason; return null }
        val h=heading!!
        val yaw=wrapAngle((90.0-h.headingDeg-config.headingOffsetDeg)*PI/180)
        val antenna=config.frame.toLocal(fix.latDeg,fix.lonDeg)
        // The fix is the main antenna; the pose is the rotation centre.
        val m=config.mainAntenna
        val centre=Vec2(antenna.x-(cos(yaw)*m.x-sin(yaw)*m.y),antenna.y-(sin(yaw)*m.x+cos(yaw)*m.y))
        rejection=null
        return PoseObservation(session,nextSequence(),receivedMs-config.latencyMs,map.mapId,map.calibrationId,
            Pose2(centre.x,centre.y,yaw),0.0,0.0,fix.satellites,true,PoseSource.RTK)
    }
    private fun check(fix:GgaFix,receivedMs:Long):String? {
        val q=config
        return when {
            fix.quality==0 -> "卫星定位无效"
            fix.quality==5 -> "RTK 仅浮点解（误差可达数十厘米），不可用于导航"
            fix.quality!=4 -> "非 RTK 固定解（解状态 ${fix.quality}），不可用于导航"
            fix.satellites<q.minSatellites -> "卫星数不足（${fix.satellites}）"
            !fix.hdop.isFinite() || fix.hdop>q.maxHdop -> "卫星几何不佳（HDOP ${fix.hdop}）"
            fix.correctionAgeS==null || fix.correctionAgeS>q.maxCorrectionAgeS -> "差分校正数据过期或缺失"
            heading==null || receivedMs-headingMs>q.headingMaxAgeMs -> "缺少双天线朝向"
            !heading!!.valid -> "双天线朝向无效"
            else -> null
        }
    }
}
