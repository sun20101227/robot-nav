package cn.robotnav.core

import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonNull
import com.google.gson.JsonObject
import com.google.gson.JsonPrimitive
import com.google.gson.Strictness
import com.google.gson.stream.JsonReader
import com.google.gson.stream.JsonToken
import java.io.StringReader
import java.math.BigDecimal
import java.net.URI
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor

/** Persistence contract from web/public/core/config.js; no reflective deserialization or I/O. */
object WebConfigCodec {
    private const val MAX_BYTES = 256 * 1024
    private const val EPS = 1e-9
    private val jsWhitespace = Regex("^[\\u0009-\\u000d\\u0020\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]*$")

    // JsonParser overwrites duplicate keys. Read the tree ourselves so every nesting level
    // rejects duplicates (including escaped aliases), without enabling Gson's lenient mode.
    private fun readValue(reader: JsonReader, depth: Int = 0): JsonElement {
        require(depth <= 32) { "JSON嵌套过深" }
        return when (reader.peek()) {
            JsonToken.BEGIN_OBJECT -> JsonObject().apply {
                reader.beginObject()
                while (reader.hasNext()) {
                    val key = reader.nextName()
                    require(!has(key)) { "JSON字段重复: $key" }
                    add(key, readValue(reader, depth + 1))
                }
                reader.endObject()
            }
            JsonToken.BEGIN_ARRAY -> JsonArray().apply {
                reader.beginArray()
                while (reader.hasNext()) add(readValue(reader, depth + 1))
                reader.endArray()
            }
            JsonToken.STRING -> JsonPrimitive(reader.nextString())
            JsonToken.NUMBER -> JsonPrimitive(BigDecimal(reader.nextString()))
            JsonToken.BOOLEAN -> JsonPrimitive(reader.nextBoolean())
            JsonToken.NULL -> { reader.nextNull(); JsonNull.INSTANCE }
            else -> throw IllegalArgumentException("JSON值无效")
        }
    }

    private fun obj(value: JsonElement?, fields: Set<String>, name: String): JsonObject {
        require(value != null && value.isJsonObject) { "$name 必须为对象" }
        val result = value.asJsonObject
        require(result.keySet() == fields) { "$name 字段缺失或含未知字段" }
        return result
    }
    private fun number(o: JsonObject, key: String, low: Double, high: Double, integer: Boolean = false): Double {
        val e = o.get(key)
        require(e != null && e.isJsonPrimitive && e.asJsonPrimitive.isNumber) { "$key 必须为数字" }
        return e.asDouble.also {
            require(it.isFinite() && it in low..high && (!integer || it == floor(it))) { "$key 超出范围" }
        }
    }
    private fun text(o: JsonObject, key: String, max: Int, empty: Boolean = false): String {
        val e = o.get(key)
        require(e != null && e.isJsonPrimitive && e.asJsonPrimitive.isString) { "$key 必须为文本" }
        return e.asString.also {
            require(it.length <= max && (empty || !jsWhitespace.matches(it)) && it.none { c -> c.code in 0..8 || c.code in 11..12 || c.code in 14..31 }) { "$key 文本无效" }
        }
    }
    private fun flag(o: JsonObject, key: String, required: Boolean? = null): Boolean {
        val e = o.get(key)
        require(e != null && e.isJsonPrimitive && e.asJsonPrimitive.isBoolean) { "$key 必须为布尔值" }
        return e.asBoolean.also { require(required == null || it == required) { "$key 不允许修改安全边界" } }
    }
    private fun fields(vararg names: String) = names.toSet()
    private fun list(o: JsonObject, key: String, limit: Int): List<JsonElement> {
        val e = o.get(key)
        require(e != null && e.isJsonArray && e.asJsonArray.size() <= limit) { "$key 数组无效" }
        return e.asJsonArray.toList()
    }
    // The web predicate treats any segments within EPS as touching. Core geometry
    // uses a narrower collinearity test, so enforce the web contract explicitly.
    private fun webIntersects(a: Vec2, b: Vec2, c: Vec2, d: Vec2): Boolean {
        val c1 = cross(a, b, c); val c2 = cross(a, b, d)
        val c3 = cross(c, d, a); val c4 = cross(c, d, b)
        if (((c1 > 0 && c2 < 0) || (c1 < 0 && c2 > 0)) &&
            ((c3 > 0 && c4 < 0) || (c3 < 0 && c4 > 0))) return true
        return pointSegmentDistance(c, a, b) <= EPS || pointSegmentDistance(d, a, b) <= EPS ||
            pointSegmentDistance(a, c, d) <= EPS || pointSegmentDistance(b, c, d) <= EPS
    }

    private fun polygon(e: JsonElement): List<Vec2> {
        require(e.isJsonArray && e.asJsonArray.size() in 3..128) { "多边形顶点数无效" }
        val points = e.asJsonArray.map { p ->
            require(p.isJsonArray && p.asJsonArray.size() == 2) { "坐标必须为二维" }
            val values = p.asJsonArray.map { n ->
                require(n.isJsonPrimitive && n.asJsonPrimitive.isNumber)
                n.asDouble.also { require(it.isFinite() && abs(it) <= 1000) }
            }
            Vec2(values[0], values[1])
        }
        validatePolygon(points)
        val sides = edges(points)
        for (i in points.indices) {
            val a = points[(i + points.size - 1) % points.size]
            val b = points[i]
            val c = points[(i + 1) % points.size]
            require(!(abs(cross(a, b, c)) <= EPS && (a.x-b.x)*(c.x-b.x)+(a.y-b.y)*(c.y-b.y) > EPS)) { "相邻边折返" }
            for (j in i + 1 until sides.size) {
                if (j == i + 1 || (i == 0 && j == sides.lastIndex)) continue
                require(!webIntersects(sides[i].first, sides[i].second, sides[j].first, sides[j].second)) { "多边形自相交或自接触" }
            }
        }
        return points
    }

    /** Returns the original validated tree, including revision; never mutates persisted state. */
    fun decode(text: String): JsonObject {
        require(text.length <= MAX_BYTES && text.toByteArray(Charsets.UTF_8).size <= MAX_BYTES) { "配置超过256KiB" }
        try {
            val root = JsonReader(StringReader(text)).use { reader ->
                reader.strictness = Strictness.STRICT
                val value = readValue(reader)
                require(reader.peek() == JsonToken.END_DOCUMENT) { "JSON尾部多余内容" }
                obj(value, fields("schemaVersion", "revision", "map", "safety", "camera", "voice", "chat", "power", "budget"), "config")
            }
            return validate(root)
        } catch (failure: IllegalArgumentException) {
            throw failure
        } catch (failure: Exception) {
            throw IllegalArgumentException("配置JSON无效", failure)
        }
    }

    private fun validate(root: JsonObject): JsonObject {
        number(root, "schemaVersion", 1.0, 1.0, true)
        number(root, "revision", 0.0, 9007199254740990.0, true)
        val map = obj(root.get("map"), fields("version", "mapId", "calibrationId", "simulationOnly", "resolutionM", "boundary", "obstacles", "vehicle", "tags"), "map")
        number(map, "version", 1.0, 1.0, true)
        text(map, "mapId", 80); text(map, "calibrationId", 80); flag(map, "simulationOnly", true)
        val resolution = number(map, "resolutionM", 0.02, 0.2)
        val boundary = polygon(map.get("boundary"))
        val obstacles = list(map, "obstacles", 64).map(::polygon)
        val vertexCount = boundary.size + obstacles.sumOf { it.size }
        require(vertexCount <= 512) { "总顶点超过512" }
        val cells = ceil((boundary.maxOf { it.x }-boundary.minOf { it.x })/resolution) * ceil((boundary.maxOf { it.y }-boundary.minOf { it.y })/resolution)
        require(cells <= 40000 && cells * vertexCount <= 2000000) { "地图计算规模过大" }
        obstacles.forEach { p ->
            require(p.all { inside(it, boundary) } && edges(p).none { (a,b) -> edges(boundary).any { (c,d) -> webIntersects(a,b,c,d) } }) { "障碍必须严格位于地图边界内部" }
        }
        val v = obj(map.get("vehicle"), fields("radiusM", "safetyMarginM", "maxSpeedMps", "maxYawRateRadps", "maxAccelMps2"), "vehicle")
        number(v, "radiusM", 0.05, 2.0); number(v, "safetyMarginM", 0.01, 1.0)
        number(v, "maxSpeedMps", 0.001, 0.1); number(v, "maxYawRateRadps", 0.001, 0.3); number(v, "maxAccelMps2", 0.001, 0.1)
        val ids = mutableSetOf<Int>()
        list(map, "tags", 128).forEach { e ->
            val tag = obj(e, fields("id", "sizeM", "x", "y", "z", "roll", "pitch", "yaw"), "tag")
            require(ids.add(number(tag, "id", 0.0, Int.MAX_VALUE.toDouble(), true).toInt())) { "标签ID重复" }
            number(tag, "sizeM", 0.001, 2.0)
            for (key in listOf("x", "y", "z")) number(tag, key, -1000.0, 1000.0)
            for (key in listOf("roll", "pitch", "yaw")) number(tag, key, -PI, PI)
        }
        // Exercise all native map/vehicle/tag constructors as well as web-specific limits.
        MapCodec.decode(map.toString())
        val s = obj(root.get("safety"), fields("stopDistanceM", "slowDistanceM", "criticalDistanceM", "slowSpeedMps", "commandTimeoutMs", "sensorFreshnessMs", "sensorSlotMs", "localizationFreshnessMs"), "safety")
        val critical = number(s, "criticalDistanceM", 0.05, 0.5)
        val stop = number(s, "stopDistanceM", 0.5, 2.0)
        val slow = number(s, "slowDistanceM", 0.3, 3.0)
        require(critical < stop && stop < slow)
        number(s, "slowSpeedMps", 0.001, 0.1); number(s, "commandTimeoutMs", 50.0, 250.0, true)
        val freshness = number(s, "sensorFreshnessMs", 100.0, 400.0, true)
        require(number(s, "sensorSlotMs", 20.0, 100.0, true) * 5 < freshness) { "五路采样总时隙必须小于有效期" }
        number(s, "localizationFreshnessMs", 50.0, 150.0, true)
        val camera = obj(root.get("camera"), fields("source", "width", "height", "tagFamily", "calibrated"), "camera")
        require(text(camera, "source", 30) in listOf("unconfigured", "simulation", "device"))
        number(camera, "width", 160.0, 3840.0, true); number(camera, "height", 120.0, 2160.0, true)
        require(text(camera, "tagFamily", 30) in listOf("tag36h11", "tag25h9", "tag16h5")); flag(camera, "calibrated")
        val voice = obj(root.get("voice"), fields("enabled", "language", "rate", "localOnly"), "voice")
        flag(voice, "enabled"); flag(voice, "localOnly", true)
        require(Regex("^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$").matches(text(voice, "language", 32)))
        number(voice, "rate", 0.5, 2.0)
        val chat = obj(root.get("chat"), fields("enabled", "model", "provider", "systemPrompt"), "chat")
        flag(chat, "enabled"); text(chat, "model", 100, true); require(text(chat, "provider", 30) == "openai"); text(chat, "systemPrompt", 4000)
        val power = obj(root.get("power"), fields("displayW", "computerW", "motorW", "otherW", "efficiency", "usableFraction", "targetHours", "batteryWh"), "power")
        for (key in listOf("displayW", "computerW", "motorW", "otherW")) number(power, key, 0.0, 10000.0)
        number(power, "efficiency", 0.01, 1.0); number(power, "usableFraction", 0.01, 1.0)
        number(power, "targetHours", 2.0, 168.0); number(power, "batteryWh", 0.0, 1000000.0)
        val budget = obj(root.get("budget"), fields("limitCny", "items"), "budget")
        number(budget, "limitCny", 0.0, 1000.0)
        val itemIds = mutableSetOf<String>()
        list(budget, "items", 200).forEach { e ->
            val item = obj(e, fields("id", "name", "quantity", "unitPriceCny", "owned", "verified", "url"), "budget.item")
            require(itemIds.add(text(item, "id", 80))) { "物料ID重复" }; text(item, "name", 200)
            number(item, "quantity", 1.0, 10000.0, true); number(item, "unitPriceCny", 0.0, 1000000.0)
            flag(item, "owned"); flag(item, "verified")
            val url = text(item, "url", 2000, true)
            if (url.isNotEmpty()) {
                val uri = URI(url)
                // URI deliberately fails closed on WHATWG-only forms (spaces, backslashes,
                // Unicode hostnames and omitted authority slashes); never resolves a URL.
                require(uri.scheme?.lowercase(java.util.Locale.ROOT) in listOf("http", "https") &&
                    !uri.host.isNullOrBlank() && uri.rawUserInfo == null && uri.port in -1..65535) { "仅允许无凭据HTTP(S)链接" }
            }
        }
        return root
    }
}
