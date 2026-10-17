package cn.robotnav.core

import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

// Independent fixture: never reads JavaScript, never relies on MapCodec.encode.
private const val WEB_DEFAULTS = """{
  "schemaVersion":1,"revision":0,
  "map":{"version":1,"mapId":"SIMULATION-6x5-v1","calibrationId":"SIMULATION-NOT-CALIBRATED",
    "simulationOnly":true,"resolutionM":0.05,"boundary":[[0,0],[6,0],[6,5],[0,5]],
    "obstacles":[[[2.7,1.5],[3.3,1.5],[3.3,3],[2.7,3]]],
    "vehicle":{"radiusM":0.35,"safetyMarginM":0.1,"maxSpeedMps":0.1,"maxYawRateRadps":0.3,"maxAccelMps2":0.1},"tags":[]},
  "safety":{"stopDistanceM":0.5,"slowDistanceM":0.8,"criticalDistanceM":0.25,"slowSpeedMps":0.08,
    "commandTimeoutMs":250,"sensorFreshnessMs":400,"sensorSlotMs":60,"localizationFreshnessMs":150},
  "camera":{"source":"unconfigured","width":640,"height":480,"tagFamily":"tag36h11","calibrated":false},
  "voice":{"enabled":false,"language":"zh-CN","rate":1,"localOnly":true},
  "chat":{"enabled":false,"model":"","provider":"openai","systemPrompt":"你是导航教学助手，不控制车辆。"},
  "power":{"displayW":30,"computerW":15,"motorW":20,"otherW":5,"efficiency":0.9,"usableFraction":0.8,"targetHours":2,"batteryWh":0},
  "budget":{"limitCny":1000,"items":[]}
}"""
private const val WEB_TAG = """{"id":7,"sizeM":0.2,"x":1,"y":2,"z":0.8,"roll":0,"pitch":0,"yaw":0.3}"""
private const val WEB_ITEM = """{"id":"motor","name":"Motor","quantity":2,"unitPriceCny":40,"owned":false,"verified":true,"url":"https://example.com/item?q=1#details"}"""

private class WebChecks {
    private var count = 0
    private val failures = mutableListOf<String>()
    fun test(name: String, body: () -> Unit) {
        count++
        try { body(); println("PASS WebConfig / $name") }
        catch (failure: Exception) {
            failures.add("$name: ${failure.javaClass.simpleName}: ${failure.message}")
            System.err.println("FAIL WebConfig / ${failures.last()}")
        }
    }
    fun finish() {
        println("WebConfig checks: $count total, ${count - failures.size} passed, ${failures.size} failed")
        check(failures.isEmpty()) { failures.joinToString("\n") }
    }
}
private fun webFixture(): JsonObject = JsonParser.parseString(WEB_DEFAULTS).asJsonObject
private fun webChange(change: (JsonObject) -> Unit): String = webFixture().apply(change).toString()
private fun webObject(root: JsonObject, path: String): JsonObject =
    if (path.isEmpty()) root else path.split('.').fold(root) { o, key -> o.getAsJsonObject(key) }
private fun webSet(root: JsonObject, path: String, value: JsonElement) {
    val split = path.lastIndexOf('.')
    val parent = if (split < 0) root else webObject(root, path.substring(0, split))
    parent.add(path.substring(split + 1), value)
}
private fun webReject(text: String) {
    try { WebConfigCodec.decode(text) } catch (_: IllegalArgumentException) { return }
    error("Invalid input accepted (or wrong exception contract)")
}
private fun webCircle(n: Int, x: Double = 3.0, y: Double = 2.5, radius: Double = 0.5): JsonArray =
    JsonArray().apply {
        repeat(n) { i -> add(JsonArray().apply {
            add(x + radius * cos(2 * PI * i / n)); add(y + radius * sin(2 * PI * i / n))
        }) }
    }

/** Standalone aggregated checks. Returns Unit; throws IllegalStateException after all failures. */
fun webConfigChecks() {
    val c = WebChecks()
    c.test("defaults valid, all fields preserved, no aliases") {
        val expected = webFixture()
        val first = WebConfigCodec.decode(WEB_DEFAULTS)
        check(first == expected)
        first.getAsJsonObject("chat").addProperty("model", "changed")
        check(WebConfigCodec.decode(WEB_DEFAULTS) == expected)
    }
    c.test("tags and budget item preserved") {
        val json = webChange {
            it.getAsJsonObject("map").getAsJsonArray("tags").add(JsonParser.parseString(WEB_TAG))
            it.getAsJsonObject("budget").getAsJsonArray("items").add(JsonParser.parseString(WEB_ITEM))
        }
        check(WebConfigCodec.decode(json) == JsonParser.parseString(json))
    }
    for (path in listOf("", "map", "map.vehicle", "safety", "camera", "voice", "chat", "power", "budget")) {
        c.test("unknown danger field in '$path'") { webReject(webChange { webObject(it, path).addProperty("disableSafety", true) }) }
        c.test("missing field in '$path'") { webReject(webChange { val o = webObject(it, path); o.remove(o.keySet().first()) }) }
    }
    for ((list, fixture) in listOf("tags" to WEB_TAG, "items" to WEB_ITEM)) {
        c.test("unknown nested $list field") {
            webReject(webChange {
                val element = JsonParser.parseString(fixture).asJsonObject.apply { addProperty("hardwareEnabled", true) }
                it.getAsJsonObject(if (list == "tags") "map" else "budget").getAsJsonArray(list).add(element)
            })
        }
        c.test("duplicate $list IDs") {
            webReject(webChange {
                val array = it.getAsJsonObject(if (list == "tags") "map" else "budget").getAsJsonArray(list)
                repeat(2) { array.add(JsonParser.parseString(fixture)) }
            })
        }
    }
    val invalidNumbers = mapOf(
        "schemaVersion" to "2", "revision" to "0.5", "map.version" to "2",
        "map.resolutionM" to "0.019", "map.vehicle.radiusM" to "2.01", "map.vehicle.safetyMarginM" to "0.009",
        "map.vehicle.maxSpeedMps" to "0.100001", "map.vehicle.maxAccelMps2" to "0.100001", "map.vehicle.maxYawRateRadps" to "0.301",
        "safety.criticalDistanceM" to "0.049", "safety.stopDistanceM" to "0.49", "safety.slowDistanceM" to "3.01",
        "safety.slowSpeedMps" to "0.101", "safety.commandTimeoutMs" to "251", "safety.sensorFreshnessMs" to "401",
        "safety.sensorSlotMs" to "19", "safety.localizationFreshnessMs" to "151", "camera.width" to "159",
        "camera.height" to "2161", "voice.rate" to "2.01", "power.displayW" to "-1", "power.computerW" to "10001",
        "power.motorW" to "10001", "power.otherW" to "-1", "power.efficiency" to "0", "power.usableFraction" to "1.01",
        "power.targetHours" to "1.99", "power.batteryWh" to "1000001", "budget.limitCny" to "1001")
    for ((path, raw) in invalidNumbers) {
        c.test("range $path") { webReject(webChange { webSet(it, path, JsonParser.parseString(raw)) }) }
        c.test("no string-number coercion $path") { webReject(webChange { webSet(it, path, com.google.gson.JsonPrimitive("1")) }) }
    }
    for ((path, raw) in listOf("map.simulationOnly" to "false", "voice.localOnly" to "false", "voice.enabled" to "1",
        "camera.calibrated" to "\"false\"", "chat.enabled" to "null", "camera.source" to "\"file\"",
        "camera.tagFamily" to "\"unknown\"", "chat.provider" to "\"other\"", "voice.language" to "\"zh_CN\"",
        "map.mapId" to "\"﻿\"", "chat.systemPrompt" to "\"bad\\u0001text\"", "camera.width" to "640.5",
        "revision" to "-1", "revision" to "9007199254740991", "map.tags" to "{}", "map.obstacles" to "null")) {
        c.test("bad value $path=$raw") { webReject(webChange { webSet(it, path, JsonParser.parseString(raw)) }) }
    }
    c.test("maximum revision safe for increment") {
        check(WebConfigCodec.decode(webChange { it.addProperty("revision", 9007199254740990L) }).get("revision").asLong == 9007199254740990L)
    }
    c.test("fault equals stop rejected") { webReject(webChange { it.getAsJsonObject("safety").addProperty("criticalDistanceM", 0.5) }) }
    c.test("stop equals slow rejected") { webReject(webChange { it.getAsJsonObject("safety").addProperty("slowDistanceM", 0.5) }) }
    c.test("five slots must be strictly fresher") { webReject(webChange { it.getAsJsonObject("safety").addProperty("sensorSlotMs", 80) }) }
    c.test("five slots just within freshness accepted") { WebConfigCodec.decode(webChange { it.getAsJsonObject("safety").addProperty("sensorSlotMs", 79) }) }
    for (url in listOf("javascript:alert(1)", "file:///tmp/a", "/relative", "https://user:secret@example.com", "https://user@example.com", "https://", "https://example.com:65536", "http://[invalid")) {
        c.test("budget URL rejected $url") { webReject(webChange {
            val item = JsonParser.parseString(WEB_ITEM).asJsonObject.apply { addProperty("url", url) }
            it.getAsJsonObject("budget").getAsJsonArray("items").add(item)
        }) }
    }
    for (url in listOf("", "http://example.com", "HTTPS://example.com:443/a%20b?q=x#y", "http://[::1]:8080/")) {
        c.test("budget URL allowed $url") { WebConfigCodec.decode(webChange {
            val item = JsonParser.parseString(WEB_ITEM).asJsonObject.apply { addProperty("url", url) }
            it.getAsJsonObject("budget").getAsJsonArray("items").add(item)
        }) }
    }
    for ((key, value) in listOf("id" to "2147483648", "sizeM" to "0.0009", "x" to "1001", "y" to "-1001", "z" to "1001", "roll" to "3.15", "pitch" to "-3.15", "yaw" to "3.15")) {
        c.test("tag range $key") { webReject(webChange {
            val tag = JsonParser.parseString(WEB_TAG).asJsonObject.apply { add(key, JsonParser.parseString(value)) }
            it.getAsJsonObject("map").getAsJsonArray("tags").add(tag)
        }) }
    }
    for (bad in listOf("", "null", "[]", "{}", "{", WEB_DEFAULTS + " {}", WEB_DEFAULTS + " true",
        "/*comment*/" + WEB_DEFAULTS, WEB_DEFAULTS.replace("\"revision\":0", "'revision':0"),
        WEB_DEFAULTS.replace("\"revision\":0", "\"revision\":NaN"), WEB_DEFAULTS.replace("\"revision\":0", "\"revision\":01"),
        WEB_DEFAULTS.replace("\"revision\":0", "\"revision\":0,\"revision\":1"),
        WEB_DEFAULTS.replace("\"maxSpeedMps\":0.1", "\"maxSpeedMps\":0.2,\"maxSpeedMps\":0.1"),
        WEB_DEFAULTS.replace("\"revision\":0", "\"revision\":0,\"rev\\u0069sion\":0"),
        WEB_DEFAULTS.replace("\"tags\":[]", "\"tags\":[],"), "[".repeat(1000) + "]".repeat(1000))) {
        c.test("strict JSON case ${bad.take(35)} length ${bad.length}") { webReject(bad) }
    }
    c.test("UTF8 size limit on otherwise valid fields, not character count") {
        val json = webChange {
            val items = it.getAsJsonObject("budget").getAsJsonArray("items")
            repeat(200) { i -> items.add(JsonParser.parseString(WEB_ITEM).asJsonObject.apply {
                addProperty("id", "item-$i"); addProperty("name", "汉".repeat(200))
                addProperty("url", "https://example.com/" + "a".repeat(700))
            }) }
        }
        check(json.length < 256 * 1024 && json.toByteArray(Charsets.UTF_8).size > 256 * 1024)
        webReject(json)
    }
    c.test("exact UTF8 byte limit accepted") {
        val padding = 256 * 1024 - WEB_DEFAULTS.toByteArray(Charsets.UTF_8).size
        check(WebConfigCodec.decode(WEB_DEFAULTS + " ".repeat(padding)) == webFixture())
    }
    c.test("ASCII size limit") { webReject(" ".repeat(256 * 1024) + WEB_DEFAULTS) }
    c.test("129 vertices rejected") { webReject(webChange { it.getAsJsonObject("map").add("boundary", webCircle(129)) }) }
    c.test("65 obstacles rejected") { webReject(webChange {
        it.getAsJsonObject("map").add("obstacles", JsonArray().apply { repeat(65) { add(webCircle(3)) } })
    }) }
    c.test("total vertex budget rejected") { webReject(webChange {
        it.getAsJsonObject("map").apply {
            addProperty("resolutionM", 0.2)
            add("obstacles", JsonArray().apply { repeat(4) { add(webCircle(128)) } })
        }
    }) }
    c.test("grid edge-work budget rejected below cell and vertex limits") { webReject(webChange {
        it.getAsJsonObject("map").add("obstacles", JsonArray().apply { repeat(2) { add(webCircle(100)) } })
    }) }
    c.test("cell budget rejected") { webReject(webChange {
        it.getAsJsonObject("map").add("boundary", JsonParser.parseString("[[0,0],[20,0],[20,20],[0,20]]"))
    }) }
    for (polygon in listOf("[[0,1],[1,1],[1,2]]", "[[1,1],[7,1],[1,2]]", "[[1,1],[2,2],[1,2],[2,1]]", "[[1,1],[2,1],[1.5,1],[2,2],[1,2]]", "[[1,1],[1,1],[2,2]]")) {
        c.test("invalid/touching obstacle $polygon") { webReject(webChange {
            it.getAsJsonObject("map").add("obstacles", JsonArray().apply { add(JsonParser.parseString(polygon)) })
        }) }
    }
    c.test("near-touching obstacle uses web EPS") { webReject(webChange {
        it.getAsJsonObject("map").add("obstacles", JsonParser.parseString("[[[0.0000000005,1],[1,1],[1,2]] ]"))
    }) }
    c.test("200 budget items accepted") { WebConfigCodec.decode(webChange {
        val items = it.getAsJsonObject("budget").getAsJsonArray("items")
        repeat(200) { i -> items.add(JsonParser.parseString(WEB_ITEM).asJsonObject.apply { addProperty("id", "item-$i") }) }
    }) }
    c.test("201 budget items rejected") { webReject(webChange {
        val items = it.getAsJsonObject("budget").getAsJsonArray("items")
        repeat(201) { i -> items.add(JsonParser.parseString(WEB_ITEM).asJsonObject.apply { addProperty("id", "item-$i") }) }
    }) }
    c.finish()
}

// Coordinator's runner can use this unambiguous name beside its own private overload.
fun extendedWebConfigChecks() = webConfigChecks()
fun main() = webConfigChecks()
