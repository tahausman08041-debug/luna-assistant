package com.alex.luna;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** Luna: opens her live dashboard, so page updates show up without a new APK. */
public class MainActivity extends Activity {
    static final String URL = "http://192.168.1.202:5005/luna/";
    WebView web;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().setStatusBarColor(Color.parseColor("#101010"));
        getWindow().setNavigationBarColor(Color.parseColor("#101010"));
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#101010"));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return !r.getUrl().toString().startsWith("http://192.168.1.202:5005/");  // only Luna's own pages
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) v.loadData("<body style='background:#101010;color:#efefe9;font-family:sans-serif;padding:40px'>"
                    + "<h2>Can't reach Luna</h2><p>Are you on the home WiFi?</p><p><a style='color:#ff3b2f' href='" + URL + "'>Try again</a></p></body>", "text/html", "utf-8");
            }
        });
        if (b != null) web.restoreState(b); else web.loadUrl(URL);
        setContentView(web);
        web.addJavascriptInterface(new Bridge(), "LunaApp");
        if (android.os.Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        if (prefs().getBoolean("notif", true)) startForegroundService(new android.content.Intent(this, AlertService.class));
        if (prefs().getBoolean("awake", false)) getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        new Thread(() -> { int v = newer(); if (v > 0) runOnUiThread(() -> new android.app.AlertDialog.Builder(this)
            .setTitle("Luna update").setMessage("A new version of the Luna app is ready. Download it now? Then tap the file to install.")
            .setPositiveButton("Update", (d, w) -> download()).setNegativeButton("Later", null).show()); }).start();
    }
    static final int VERSION = 4;
    android.media.MediaRecorder recorder;
    java.io.File voiceFile;
    android.content.SharedPreferences prefs() { return getSharedPreferences("luna", MODE_PRIVATE); }

    int newer() {  // the version number on Luna if it's higher than this app, else 0
        try {
            java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL("http://192.168.1.202:5005/luna/app/version").openConnection();
            c.setConnectTimeout(4000); c.setReadTimeout(5000);
            int v = new org.json.JSONObject(new java.util.Scanner(c.getInputStream()).useDelimiter("\\A").next()).optInt("version", 0);
            return v > VERSION ? v : 0;
        } catch (Exception e) { return 0; }
    }

    void download() {
        startActivity(new android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse("http://192.168.1.202:5005/luna/app/Luna.apk")));
    }

    /** The page's "App settings" talk to the app through this */
    class Bridge {
        @android.webkit.JavascriptInterface public String version() { return "1.3"; }
        @android.webkit.JavascriptInterface public void recStart() {
            if (checkSelfPermission("android.permission.RECORD_AUDIO") != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{"android.permission.RECORD_AUDIO"}, 2));
                done(false, "Allow the microphone, then try again");
                return;
            }
            try {
                voiceFile = new java.io.File(getCacheDir(), "voice.m4a");
                recorder = new android.media.MediaRecorder();
                recorder.setAudioSource(android.media.MediaRecorder.AudioSource.MIC);
                recorder.setOutputFormat(android.media.MediaRecorder.OutputFormat.MPEG_4);
                recorder.setAudioEncoder(android.media.MediaRecorder.AudioEncoder.AAC);
                recorder.setAudioSamplingRate(44100);
                recorder.setAudioEncodingBitRate(96000);
                recorder.setOutputFile(voiceFile.getAbsolutePath());
                recorder.prepare();
                recorder.start();
            } catch (Exception e) { recorder = null; done(false, "The microphone didn't start"); }
        }
        @android.webkit.JavascriptInterface public void recStop() {
            if (recorder == null) return;
            try { recorder.stop(); } catch (Exception e) { recorder.release(); recorder = null; done(false, "Too short, hold it longer"); return; }
            recorder.release(); recorder = null;
            new Thread(() -> {
                try {
                    java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL("http://192.168.1.202:5005/luna/voice").openConnection();
                    c.setDoOutput(true); c.setRequestMethod("POST"); c.setConnectTimeout(5000); c.setReadTimeout(60000);
                    String cookie = android.webkit.CookieManager.getInstance().getCookie("http://192.168.1.202:5005");
                    if (cookie != null) c.setRequestProperty("Cookie", cookie);
                    c.setRequestProperty("Content-Type", "audio/mp4");
                    byte[] data = java.nio.file.Files.readAllBytes(voiceFile.toPath());
                    c.getOutputStream().write(data);
                    int code = c.getResponseCode();
                    java.io.InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
                    org.json.JSONObject o = new org.json.JSONObject(new java.util.Scanner(in).useDelimiter("\\A").next());
                    done(o.optBoolean("ok"), o.optString("msg"));
                } catch (Exception e) { done(false, "Couldn't reach Luna"); }
            }).start();
        }
        void done(boolean ok, String msg) {
            String js = "window.voiceSent&&voiceSent(" + ok + "," + org.json.JSONObject.quote(msg) + ")";
            runOnUiThread(() -> web.evaluateJavascript(js, null));
        }
        @android.webkit.JavascriptInterface public boolean notifications() { return prefs().getBoolean("notif", true); }
        @android.webkit.JavascriptInterface public void setNotifications(boolean on) {
            prefs().edit().putBoolean("notif", on).apply();
            android.content.Intent i = new android.content.Intent(MainActivity.this, AlertService.class);
            if (on) startForegroundService(i); else stopService(i);
        }
        @android.webkit.JavascriptInterface public boolean keepAwake() { return prefs().getBoolean("awake", false); }
        @android.webkit.JavascriptInterface public void setKeepAwake(boolean on) {
            prefs().edit().putBoolean("awake", on).apply();
            runOnUiThread(() -> { if (on) getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                                   else getWindow().clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); });
        }
        @android.webkit.JavascriptInterface public void quietSettings() {
            startActivity(new android.content.Intent(android.provider.Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, getPackageName()).putExtra(android.provider.Settings.EXTRA_CHANNEL_ID, "bg"));
        }
        @android.webkit.JavascriptInterface public String checkUpdate() {
            int v = newer();
            if (v > 0) { runOnUiThread(MainActivity.this::download); return "Downloading the new version, tap it to install."; }
            return "You have the newest version (1.3).";
        }
    }

    @Override protected void onSaveInstanceState(Bundle o) { super.onSaveInstanceState(o); web.saveState(o); }
    @Override protected void onPause() { super.onPause(); CookieManager.getInstance().flush(); }
    @Override public void onBackPressed() { if (web.canGoBack()) web.goBack(); else super.onBackPressed(); }
}
