package cn.robotnav.core

import com.google.gson.GsonBuilder
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlin.math.*

data class VehicleConfig(val radiusM:Double,val safetyMarginM:Double,
    val maxSpeedMps:Double=0.15,val maxYawRateRadps:Double=0.3,val maxAccelMps2:Double=0.1) {
    init {
        require(radiusM.isFinite() && radiusM in 0.05..2.0)
        require(safetyMarginM.isFinite() && safetyMarginM in 0.01..1.0)
        require(maxSpeedMps.isFinite() && maxSpeedMps>0 && maxSpeedMps<=0.15)
        require(maxYawRateRadps.isFinite() && maxYawRateRadps>0 && maxYawRateRadps<=0.3)
        require(maxAccelMps2.isFinite() && maxAccelMps2>0 && maxAccelMps2<=0.2)
    }
    val clearanceM get()=radiusM+safetyMarginM
}
/** T_map_tag, metres/radians, R=Rz(yaw)*Ry(pitch)*Rx(roll); detector axes need adapter. */
data class TagDefinition(val id:Int,val sizeM:Double,val x:Double,val y:Double,val z:Double,
    val roll:Double,val pitch:Double,val yaw:Double) {
    init {
        require(id>=0 && sizeM.isFinite() && sizeM>0 && sizeM<=2)
        require(listOf(x,y,z,roll,pitch,yaw).all { it.isFinite() })
    }
}
data class MapData(val version:Int,val mapId:String,val calibrationId:String,val simulationOnly:Boolean,
    val resolutionM:Double,val boundary:List<Vec2>,val obstacles:List<List<Vec2>>,
    val vehicle:VehicleConfig,val tags:List<TagDefinition>) {
    init {
        require(version==1 && mapId.isNotBlank() && calibrationId.isNotBlank())
        require(mapId.length<=80 && calibrationId.length<=80)
        require(resolutionM.isFinite() && resolutionM in 0.02..0.2)
        validatePolygon(boundary)
        require(obstacles.size<=128)
        obstacles.forEach { p -> validatePolygon(p); require(p.all { inside(it,boundary) }) }
        require(tags.map { it.id }.distinct().size==tags.size)
        val width=ceil((boundary.maxOf { it.x }-boundary.minOf { it.x })/resolutionM)
        val height=ceil((boundary.maxOf { it.y }-boundary.minOf { it.y })/resolutionM)
        require(width*height<=250000) { "Prototype grid too large" }
        require(simulationOnly || tags.isNotEmpty()) { "Real map requires fixed tags" }
    }
}
/** Explicit parsing: do not let reflection bypass Kotlin constructors/validation. */
object MapCodec {
    private fun JsonObject.required(name:String):JsonElement = get(name) ?: error("Missing $name")
    private fun JsonObject.number(name:String):Double {
        val e=required(name); require(e.isJsonPrimitive && e.asJsonPrimitive.isNumber)
        return e.asDouble.also { require(it.isFinite()) }
    }
    private fun JsonObject.integer(name:String):Int {
        val n=number(name); require(n==floor(n) && n>=Int.MIN_VALUE && n<=Int.MAX_VALUE); return n.toInt()
    }
    private fun JsonObject.text(name:String):String {
        val e=required(name); require(e.isJsonPrimitive && e.asJsonPrimitive.isString); return e.asString
    }
    private fun JsonObject.flag(name:String):Boolean {
        val e=required(name); require(e.isJsonPrimitive && e.asJsonPrimitive.isBoolean); return e.asBoolean
    }
    private fun points(e:JsonElement):List<Vec2> = e.asJsonArray.map { p ->
        val a=p.asJsonArray; require(a.size()==2)
        require(a.all { it.isJsonPrimitive && it.asJsonPrimitive.isNumber })
        Vec2(a[0].asDouble,a[1].asDouble)
    }
    fun decode(text:String):MapData {
        require(text.length<=1_000_000) { "Oversized map" }
        val o=JsonParser.parseString(text).asJsonObject
        val v=o.required("vehicle").asJsonObject
        return MapData(o.integer("version"),o.text("mapId"),o.text("calibrationId"),o.flag("simulationOnly"),
            o.number("resolutionM"),points(o.required("boundary")),
            o.required("obstacles").asJsonArray.map { points(it) },
            VehicleConfig(v.number("radiusM"),v.number("safetyMarginM"),v.number("maxSpeedMps"),
                v.number("maxYawRateRadps"),v.number("maxAccelMps2")),
            o.required("tags").asJsonArray.map { e -> val t=e.asJsonObject
                TagDefinition(t.integer("id"),t.number("sizeM"),t.number("x"),t.number("y"),t.number("z"),
                    t.number("roll"),t.number("pitch"),t.number("yaw")) })
    }
    fun encode(map:MapData):String {
        val root=linkedMapOf<String,Any>("version" to map.version,"mapId" to map.mapId,
            "calibrationId" to map.calibrationId,"simulationOnly" to map.simulationOnly,
            "resolutionM" to map.resolutionM,"boundary" to map.boundary.map { listOf(it.x,it.y) },
            "obstacles" to map.obstacles.map { p->p.map { listOf(it.x,it.y) } },
            "vehicle" to map.vehicle,"tags" to map.tags)
        return GsonBuilder().setPrettyPrinting().create().toJson(root)
    }
}
