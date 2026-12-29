package uy.enodia.app;

import android.content.Context;
import android.content.BroadcastReceiver;
import android.content.Intent;
import android.content.IntentFilter;
import android.net.wifi.ScanResult;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Request a sweep when the OS permits it and consume all recent system results. */
final class WifiScanner {
    interface Listener {
        void results(String payload, long now, long wall, String association);
        void status(String text, boolean throttled);
        void failed(Exception error);
    }

    // Android charges the app's scan budget across activities and modes.
    private static final ScanSchedule SCHEDULE = new ScanSchedule();
    private static final long POLL_MS = 2_500;
    private final Context context;
    private final WifiManager wifi;
    private final Listener listener;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::poll;
    private final BroadcastReceiver updates = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (running && intent.getBooleanExtra(WifiManager.EXTRA_RESULTS_UPDATED, false)) read();
        }
    };
    private boolean running;
    private boolean refused;
    private long lastReading;

    WifiScanner(Context context, WifiManager wifi, Listener listener) {
        this.context = context;
        this.wifi = wifi;
        this.listener = listener;
    }

    void start() {
        if (running) return;
        var filter = new IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION);
        if (Build.VERSION.SDK_INT >= 33) context.registerReceiver(updates, filter, Context.RECEIVER_EXPORTED);
        else context.registerReceiver(updates, filter);
        running = true;
        refused = false;
        lastReading = 0;
        poll();
    }

    void stop() {
        handler.removeCallbacks(tick);
        if (!running) return;
        running = false;
        context.unregisterReceiver(updates);
    }

    void markReading(long timestampUs) {
        lastReading = timestampUs / 1_000;
    }

    @SuppressWarnings("deprecation")
    private void poll() {
        if (!running) return;
        try {
            long now = SystemClock.elapsedRealtime();
            boolean throttled = Build.VERSION.SDK_INT >= 30
                    ? wifi.isScanThrottleEnabled() : Build.VERSION.SDK_INT >= 28;
            if (wifi.isWifiEnabled()) {
                read();
                if (!running) return;
                if (SCHEDULE.remaining(now, throttled) == 0) {
                    refused = !wifi.startScan();
                    SCHEDULE.record(now, !refused);
                }
                long next = (SCHEDULE.remaining(now, throttled) + 999) / 1_000;
                String age = lastReading == 0 ? "Esperando redes recientes"
                        : "Última lectura hace " + (Math.max(0, now - lastReading) / 1_000) + " s";
                String request = refused ? "Android aplazó la solicitud · reintento en " : "Próximo intento en ";
                listener.status(age + " · " + request + next + " s", throttled);
            } else {
                listener.status("El Wi-Fi está apagado.", false);
            }
            handler.postDelayed(tick, POLL_MS);
        } catch (SecurityException error) {
            listener.failed(error);
        }
    }

    @SuppressWarnings("deprecation")
    private void read() {
        try {
            var results = wifi.getScanResults();
            long now = SystemClock.elapsedRealtimeNanos() / 1_000;
            long wall = System.currentTimeMillis();
            WifiInfo connected = wifi.getConnectionInfo();
            String ssid = connected == null ? null : connected.getSSID();
            String bssid = connected == null ? null : connected.getBSSID();
            String association = connected == null || connected.getNetworkId() == -1 ? "Sin conexión Wi-Fi"
                    : ssid == null || WifiManager.UNKNOWN_SSID.equals(ssid) ? "Conectada por Wi-Fi"
                    : "Conectada a " + ssid;
            var rows = new JSONArray();
            for (ScanResult result : results) {
                rows.put(new JSONObject()
                        .put("ssid", result.SSID)
                        .put("bssid", result.BSSID)
                        .put("rssi", result.level)
                        .put("frequency", result.frequency)
                        .put("timestamp", result.timestamp)
                        .put("capabilities", result.capabilities)
                        .put("connected", result.BSSID != null && result.BSSID.equalsIgnoreCase(bssid)));
            }
            listener.results(rows.toString(), now, wall, association);
        } catch (JSONException | SecurityException error) {
            listener.failed(error);
        }
    }
}
