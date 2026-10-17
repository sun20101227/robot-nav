package cn.robotnav.core

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import fi.iki.elonen.NanoHTTPD
import java.io.ByteArrayInputStream

/** Read-only static files (a directory on the PC, APK assets on Android). Paths are pre-whitelisted. */
fun interface StaticSource { fun read(path:String):ByteArray? }

/**
 * HTTP transport for NavAuthority. Same-origin only, no query strings, JSON bodies <= 256 KiB,
 * writes need X-Robot-Request: 1, every identity is rate limited (the assistant stop is exempt).
 */
class NavHttpServer(private val authority:NavAuthority,bind:String,private val port:Int,
    private val allowedHosts:Set<String>,private val statics:StaticSource?,private val tls:Boolean=false,
    private val simControl:((String,JsonObject)->Unit)?=null):NanoHTTPD(bind,port) {

    companion object {
        const val MAX_BODY=262_144
        val STATIC_FILES=mapOf("/" to "remote/index.html","/remote/index.html" to "remote/index.html",
            "/remote/display.html" to "remote/display.html","/remote/app.js" to "remote/app.js",
            "/remote/display.js" to "remote/display.js","/remote/common.js" to "remote/common.js",
            "/remote/style.css" to "remote/style.css")
        private const val CSP="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    }

    private fun json(status:Response.IStatus,body:JsonObject):Response =
        newFixedLengthResponse(status,"application/json; charset=utf-8",body.toString()).also { secure(it); it.addHeader("Cache-Control","no-store") }
    /** NanoHTTPD's enum lacks 422 and friends; use the numeric code verbatim. */
    private class Code(private val code:Int):Response.IStatus {
        override fun getDescription()="$code ${if(code<400) "OK" else "Error"}"
        override fun getRequestStatus()=code
    }
    private fun error(code:Int,message:String)=json(Code(code),JsonObject().apply { addProperty("error",message) })
    private fun secure(r:Response) {
        r.addHeader("Content-Security-Policy",CSP); r.addHeader("X-Content-Type-Options","nosniff")
        r.addHeader("Referrer-Policy","no-referrer"); r.addHeader("X-Frame-Options","DENY")
    }

    override fun serve(session:IHTTPSession):Response {
        try {
            val headers=session.headers
            val host=headers["host"] ?: ""
            if(host !in allowedHosts) return error(403,"Host不允许")
            val origin="${if(tls) "https" else "http"}://$host"
            if((headers["origin"]!=null && headers["origin"]!=origin) || headers["sec-fetch-site"]=="cross-site") return error(403,"不允许跨源请求")
            if(!session.queryParameterString.isNullOrEmpty()) return error(400,"地址不能含查询参数")
            val path=session.uri
            val method=session.method
            if(!path.startsWith("/api/")) {
                if(method!=Method.GET) return error(405,"方法不支持")
                val file=STATIC_FILES[path] ?: return error(404,"资源不存在")
                val bytes=statics?.read(file) ?: return error(404,"资源不存在")
                val mime=when { file.endsWith(".css") -> "text/css"; file.endsWith(".js") -> "text/javascript"; else -> "text/html" }
                return newFixedLengthResponse(Response.Status.OK,"$mime; charset=utf-8",ByteArrayInputStream(bytes),bytes.size.toLong())
                    .also { secure(it); it.addHeader("Cache-Control","no-cache") }
            }
            if(method!=Method.GET && method!=Method.POST) return error(405,"方法不支持")
            if(method==Method.POST && headers["x-robot-request"]!="1") return error(403,"缺少操作标识")
            // Pairing is the only unauthenticated API; it is globally rate limited.
            if(path=="/api/pair" && method==Method.POST) { authority.rateLimit("pair",5); return json(Response.Status.OK,authority.pairRequest(body(session))) }
            if(path=="/api/pair/status" && method==Method.POST) { authority.rateLimit("pair-status",10); return json(Response.Status.OK,authority.pairStatus(body(session))) }
            val token=headers["authorization"]?.let { Regex("^Bearer ([a-f0-9]{64})$").find(it)?.groupValues?.get(1) }
            val id=authority.identify(token) ?: return error(401,"请输入有效配对令牌或完成手机配对")
            val assistantStop=(id.role==Role.ASSISTANT && path=="/api/assistant/stop" || path=="/api/stop") && method==Method.POST
            if(!assistantStop) authority.rateLimit(id.key,when(id.role) { Role.CONTROLLER,Role.REMOTE -> 40; Role.OBSERVER -> 10; Role.ASSISTANT -> 6 })
            if(path=="/api/capabilities" && method==Method.GET) return json(Response.Status.OK,authority.capabilities(id.role))
            if(path.startsWith("/api/assistant/")) {
                if(id.role!=Role.ASSISTANT) return error(403,"该身份没有接口权限")
                return when {
                    path=="/api/assistant/state" && method==Method.GET -> json(Response.Status.OK,authority.assistantState())
                    path=="/api/assistant/goal" && method==Method.POST -> json(Response.Status.OK,authority.proposeGoal(body(session)))
                    path=="/api/assistant/stop" && method==Method.POST -> { body(session); json(Response.Status.OK,authority.assistantStop()) }
                    else -> error(404,"助手接口不存在")
                }
            }
            if(id.role==Role.ASSISTANT) return error(403,"该身份没有接口权限")
            when {
                path=="/api/state" && method==Method.GET -> return json(Response.Status.OK,authority.state(id))
                path=="/api/map" && method==Method.GET -> return json(Response.Status.OK,authority.mapView())
            }
            if(id.role==Role.OBSERVER) return error(403,"只读身份不能操作")
            return when {
                path=="/api/logs" && method==Method.GET -> json(Response.Status.OK,authority.logs())
                path=="/api/stop" && method==Method.POST -> json(Response.Status.OK,authority.softStop(id,body(session)))
                path=="/api/lease" && method==Method.POST -> json(Response.Status.OK,authority.acquire(id,body(session)))
                path=="/api/control" && method==Method.POST -> json(Response.Status.OK,authority.command(id,body(session)))
                path=="/api/sim" && method==Method.POST -> {
                    val control=simControl
                    if(control==null || id.role!=Role.CONTROLLER) return error(403,"仅仿真模式下的车上控制端可用")
                    val b=body(session); val name=b["name"]?.takeIf { it.isJsonPrimitive }?.asString ?: return error(422,"缺少 name")
                    synchronized(authority) { control(name,b) }
                    json(Response.Status.OK,authority.state(id))
                }
                else -> error(404,"接口不存在")
            }
        } catch(e:AuthorityError) { return error(e.status,e.message ?: "请求失败") }
        catch(e:Exception) { return error(500,"服务处理失败，未授予运动许可") }
    }

    private fun body(session:IHTTPSession):JsonObject {
        val type=session.headers["content-type"] ?: ""
        if(!Regex("^application/json(\\s*;.*)?$",RegexOption.IGNORE_CASE).matches(type)) throw AuthorityError(415,"需要JSON请求")
        val length=session.headers["content-length"]?.toIntOrNull() ?: throw AuthorityError(411,"需要 Content-Length")
        if(length<0 || length>MAX_BODY) throw AuthorityError(413,"请求过大")
        val buffer=ByteArray(length); var read=0
        while(read<length) { val n=session.inputStream.read(buffer,read,length-read); if(n<0) break; read+=n }
        if(read!=length) throw AuthorityError(400,"请求体不完整")
        return try { JsonParser.parseString(String(buffer,Charsets.UTF_8)).asJsonObject } catch(e:Exception) { throw AuthorityError(400,"JSON无效") }
    }
}
