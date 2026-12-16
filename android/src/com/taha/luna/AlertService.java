package com.alex.luna;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.IBinder;
import android.webkit.CookieManager;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Scanner;
import org.json.JSONArray;
import org.json.JSONObject;

/** Checks Luna every 30 s (home WiFi only) and shows her alerts as Luna notifications. */
public class AlertService extends Service {
    static final String BASE = "http://192.168.1.202:5005";
    volatile boolean running = true;

    @Override public int onStartCommand(Intent i, int f, int id) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("bg", "Luna running", NotificationManager.IMPORTANCE_MIN));
        nm.createNotificationChannel(new NotificationChannel("alerts", "Luna alerts", NotificationManager.IMPORTANCE_HIGH));
        startForeground(1, new Notification.Builder(this, "bg").setContentTitle("Luna").setContentText("Watching for alerts on home WiFi")
            .setSmallIcon(R.mipmap.ic_launcher).setContentIntent(open()).build());
        new Thread(this::loop).start();
        return START_STICKY;
    }

    PendingIntent open() {
        return PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
    }

    void loop() {
        SharedPreferences p = getSharedPreferences("luna", MODE_PRIVATE);
        NotificationManager nm = getSystemService(NotificationManager.class);
        int n = 100;
        while (running) {
            try {
                double since = Double.longBitsToDouble(p.getLong("since", Double.doubleToLongBits(System.currentTimeMillis() / 1000.0)));
                HttpURLConnection c = (HttpURLConnection) new URL(BASE + "/luna/pushes?wait=50&since=" + since).openConnection();
                c.setConnectTimeout(5000); c.setReadTimeout(65000);
                String cookie = CookieManager.getInstance().getCookie(BASE);
                if (cookie != null) c.setRequestProperty("Cookie", cookie);
                if (c.getResponseCode() == 200) {
                    InputStream in = c.getInputStream();
                    JSONObject o = new JSONObject(new Scanner(in).useDelimiter("\\A").next());
                    JSONArray a = o.getJSONArray("pushes");
                    for (int k = 0; k < a.length(); k++) {
                        JSONObject x = a.getJSONObject(k);
                        nm.notify(n++, new Notification.Builder(this, "alerts").setContentTitle(x.optString("title", "Luna"))
                            .setContentText(x.optString("text")).setStyle(new Notification.BigTextStyle().bigText(x.optString("text")))
                            .setSmallIcon(R.mipmap.ic_launcher).setAutoCancel(true).setContentIntent(open()).build());
                        since = Math.max(since, x.getDouble("at"));
                    }
                    p.edit().putLong("since", Double.doubleToLongBits(Math.max(since, a.length() == 0 ? o.getDouble("now") : since))).apply();
                }
                c.disconnect();
                if (!running) return;
                continue;  // Luna answers the moment there's news, so ask again straight away
            } catch (Exception e) { /* not on home WiFi or Luna restarting: try again in a bit */ }
            try { Thread.sleep(30000); } catch (InterruptedException e) { return; }
        }
    }

    @Override public void onDestroy() { running = false; super.onDestroy(); }
    @Override public IBinder onBind(Intent i) { return null; }
}
