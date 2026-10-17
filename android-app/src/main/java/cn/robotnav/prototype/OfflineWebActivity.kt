package cn.robotnav.prototype

import android.app.Activity
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.webkit.GeolocationPermissions
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ServiceWorkerClient
import android.webkit.ServiceWorkerController
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import cn.robotnav.core.WebConfigCodec
import com.google.gson.JsonObject
import java.io.ByteArrayInputStream
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.Locale

class OfflineWebActivity : Activity() {
    private lateinit var root: LinearLayout
    private var web: WebView? = null
    private val configFile by lazy { File(filesDir, "offline-web-config.json") }
    private val configLock = Any()
    private val speechLock = Any()
    private var tts: TextToSpeech? = null
    private var speechReady = false
    @Volatile private var speechError: String? = null
    @Volatile private var foreground = false
    @Volatile private var trustedPage = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(TextView(this).apply {
            text = "SIMULATION · 离线网页 · 无电机接口 · 离开页面即停止并重置演示"
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.rgb(125, 34, 39))
            setPadding(16, 12, 16, 12)
        })
        root.addView(Button(this).apply {
            text = "返回原生仿真（保持暂停）"
            setOnClickListener { finish() }
        })
        setContentView(root)
        tts = TextToSpeech(applicationContext) { status ->
            synchronized(speechLock) { speechReady = status == TextToSpeech.SUCCESS }
        }
        tts?.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) { speechError = null }
            override fun onDone(utteranceId: String?) = Unit
            @Deprecated("Required by Android")
            override fun onError(utteranceId: String?) { speechError = "离线语音合成失败" }
            override fun onError(utteranceId: String?, errorCode: Int) {
                speechError = "离线语音合成失败（$errorCode）；未切换网络语音"
            }
        })
        val workers = ServiceWorkerController.getInstance()
        workers.serviceWorkerWebSettings.apply {
            setAllowContentAccess(false)
            setAllowFileAccess(false)
            setBlockNetworkLoads(true)
        }
        workers.setServiceWorkerClient(object : ServiceWorkerClient() {
            override fun shouldInterceptRequest(request: WebResourceRequest): WebResourceResponse = blocked()
        })
    }

    override fun onResume() {
        super.onResume()
        foreground = true
        createWebView()
    }

    override fun onPause() {
        foreground = false
        trustedPage = false
        stopSpeech()
        web?.let { view ->
            view.evaluateJavascript("window.dispatchEvent(new Event('robot-background'));", null)
            view.stopLoading()
            view.removeJavascriptInterface("RobotNative")
            view.onPause()
            root.removeView(view)
            // Destroying the JS context also stops timers if the lifecycle event cannot execute in time.
            view.destroy()
        }
        web = null
        super.onPause()
    }

    override fun onDestroy() {
        synchronized(speechLock) {
            speechReady = false
            tts?.stop()
            tts?.shutdown()
            tts = null
        }
        super.onDestroy()
    }

    @Suppress("DEPRECATION")
    private fun createWebView() {
        val view = WebView(this)
        web = view
        WebView.setWebContentsDebuggingEnabled(false)
        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            allowFileAccessFromFileURLs = false
            allowUniversalAccessFromFileURLs = false
            blockNetworkLoads = true
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            mediaPlaybackRequiresUserGesture = true
            setGeolocationEnabled(false)
            cacheMode = WebSettings.LOAD_NO_CACHE
        }
        view.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) = request.deny()
            override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
                callback.invoke(origin, false, false)
            }
            override fun onShowFileChooser(webView: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                callback.onReceiveValue(null)
                return true
            }
        }
        view.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                !request.isForMainFrame || request.method != "GET" || !isEntry(request.url)

            override fun shouldOverrideUrlLoading(view: WebView, url: String): Boolean = !isEntry(Uri.parse(url))

            override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                trustedPage = foreground && isEntry(Uri.parse(url))
                if (!trustedPage) view.stopLoading()
            }

            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
                if (request.method != "GET" || !isLocal(request.url)) return blocked()
                val path = request.url.encodedPath ?: return blocked()
                val mime = resourcesByPath[path] ?: return blocked()
                return try {
                    WebResourceResponse(mime, "UTF-8", 200, "OK", responseHeaders,
                        assets.open(path.removePrefix("/")))
                } catch (_: java.io.IOException) {
                    WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", responseHeaders,
                        ByteArrayInputStream("Missing packaged resource".toByteArray()))
                }
            }

            override fun onRenderProcessGone(view: WebView, detail: android.webkit.RenderProcessGoneDetail): Boolean {
                foreground = false
                trustedPage = false
                stopSpeech()
                root.removeView(view)
                view.destroy()
                web = null
                root.addView(TextView(this@OfflineWebActivity).apply { text = "网页进程已停止；返回原生页面后重新打开。" })
                return true
            }
        }
        view.setDownloadListener { _, _, _, _, _ -> }
        view.addJavascriptInterface(NativeBridge(), "RobotNative")
        root.addView(view, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        view.loadUrl(ENTRY)
    }

    private fun authorized() = foreground && trustedPage
    private fun error(message: String) = JsonObject().apply { addProperty("error", message) }.toString()
    private fun ok() = "{\"queued\":true,\"local\":true,\"offlineVerified\":false}"

    private fun stopSpeech() = synchronized(speechLock) { tts?.stop(); Unit }

    private fun readConfig(): String? {
        if (!configFile.exists()) return null
        require(configFile.length() <= 262144) { "已保存配置过大" }
        return configFile.readText(Charsets.UTF_8)
    }

    private fun writeConfig(json: String, rejected: String?) {
        if (rejected != null) {
            FileOutputStream(File(filesDir, "offline-web-config.rejected.json")).use {
                it.write(rejected.toByteArray(Charsets.UTF_8))
                it.fd.sync()
            }
        }
        val temporary = File.createTempFile("offline-config-", ".tmp", filesDir)
        try {
            FileOutputStream(temporary).use {
                it.write(json.toByteArray(Charsets.UTF_8))
                it.fd.sync()
            }
            Files.move(temporary.toPath(), configFile.toPath(), StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING)
        } finally { temporary.delete() }
    }

    private fun installedOfflineVoice(voice: android.speech.tts.Voice) =
        !voice.isNetworkConnectionRequired && TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in voice.features

    private inner class NativeBridge {
        @JavascriptInterface
        fun loadConfig(): String = synchronized(configLock) {
            if (!authorized()) return@synchronized error("页面不可信或已在后台")
            try {
                val saved = readConfig() ?: return@synchronized ""
                WebConfigCodec.decode(saved).toString()
            } catch (_: Exception) { error("已保存配置损坏；页面会提供安全默认草稿。显式保存会备份旧值并恢复，仍不授权运动") }
        }

        @JavascriptInterface
        fun saveConfig(json: String): String = synchronized(configLock) {
            if (!authorized()) return@synchronized error("页面不可信或已在后台")
            try {
                val config = WebConfigCodec.decode(json)
                val previous = readConfig()
                var corruptPrevious = false
                val revision = if (previous == null) 0L else try {
                    WebConfigCodec.decode(previous).get("revision").asLong
                } catch (_: Exception) { corruptPrevious = true; 0L }
                if (config.get("revision").asLong != revision) return@synchronized error("配置版本冲突，请重新加载")
                config.addProperty("revision", revision + 1)
                WebConfigCodec.decode(config.toString())
                writeConfig(config.toString(), if (corruptPrevious) previous else null)
                config.toString()
            } catch (exception: Exception) { error("配置拒绝：${exception.message ?: "无效JSON"}") }
        }

        @JavascriptInterface
        fun status(): String {
            if (!authorized()) return error("页面不可信或已在后台")
            val offlineVoice = synchronized(speechLock) {
                speechReady && tts?.voices?.any { installedOfflineVoice(it) } == true
            }
            return JsonObject().apply {
                addProperty("simulationOnly", true)
                addProperty("platform", "android")
                addProperty("offline", true)
                addProperty("chatAvailable", false)
                addProperty("ttsAvailable", offlineVoice)
                addProperty("ttsError", speechError)
                addProperty("hardwareConnected", false)
            }.toString()
        }

        @JavascriptInterface
        fun speak(text: String, rate: Double): String {
            if (!authorized()) return error("页面不可信或已在后台")
            if (text.isBlank() || text.length > 2000 || !rate.isFinite() || rate !in 0.5..2.0) return error("语音参数无效")
            val voiceConfig = synchronized(configLock) {
                try {
                    val saved = readConfig() ?: return error("请先保存语音设置")
                    WebConfigCodec.decode(saved).getAsJsonObject("voice")
                } catch (_: Exception) { return error("语音配置无效") }
            }
            if (!voiceConfig.get("enabled").asBoolean) return error("语音未启用")
            val language = Locale.forLanguageTag(voiceConfig.get("language").asString)
            return synchronized(speechLock) {
                if (!authorized() || !speechReady) return@synchronized error("离线语音引擎尚未就绪")
                val engine = tts ?: return@synchronized error("离线语音不可用")
                val voices = engine.voices.orEmpty().filter { installedOfflineVoice(it) && it.locale.language == language.language }
                val voice = voices.firstOrNull { it.locale == language } ?: voices.firstOrNull()
                    ?: return@synchronized error("缺少所选语言的离线语音包；不会联网下载")
                if (engine.setVoice(voice) != TextToSpeech.SUCCESS || engine.setSpeechRate(rate.toFloat()) != TextToSpeech.SUCCESS) {
                    return@synchronized error("离线语音设置失败")
                }
                if (engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "robot-offline") != TextToSpeech.SUCCESS) {
                    return@synchronized error("离线语音排队失败")
                }
                ok()
            }
        }

        @JavascriptInterface
        fun stopSpeech() { this@OfflineWebActivity.stopSpeech() }
    }

    companion object {
        private const val HOST = "appassets.androidplatform.net"
        private const val ENTRY = "https://$HOST/index.html"
        private val resourcesByPath = mapOf(
            "/index.html" to "text/html", "/styles.css" to "text/css", "/app.js" to "text/javascript",
            "/api-client.js" to "text/javascript", "/latch.js" to "text/javascript", "/core/config.js" to "text/javascript",
            "/core/geometry.js" to "text/javascript", "/core/planner.js" to "text/javascript",
            "/core/simulation.js" to "text/javascript"
        )
        private val responseHeaders = mapOf(
            "Content-Security-Policy" to "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; worker-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
            "X-Content-Type-Options" to "nosniff", "Cache-Control" to "no-store",
            "Referrer-Policy" to "no-referrer"
        )
        private fun isLocal(uri: Uri): Boolean = uri.scheme == "https" && uri.host == HOST &&
            uri.port == -1 && uri.userInfo == null && uri.encodedQuery == null
        private fun isEntry(uri: Uri): Boolean = isLocal(uri) && uri.encodedPath == "/index.html"
        private fun blocked() = WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden", responseHeaders,
            ByteArrayInputStream("Only packaged simulation resources are available".toByteArray()))
    }
}
