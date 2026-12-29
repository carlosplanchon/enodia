package uy.enodia.app;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.wifi.WifiManager;
import android.os.Binder;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.LinkedHashMap;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Owns one long-running Enodia use case, its sensors and its foreground lifetime. */
public final class SessionService extends Service implements WifiScanner.Listener {
    public interface Listener { void changed(Snapshot snapshot); }

    public record Snapshot(
            String mode,
            String status,
            String radio,
            String association,
            boolean throttled,
            int scans,
            int fixes,
            int networks,
            String guideStatus,
            String page,
            String position,
            String journal,
            String error
    ) { }

    private enum Mode { IDLE, STARTING, MAPPING, GUIDING, FINISHING }

    private static final String TAG = "EnodiaSession";
    private static final String CHANNEL = "enodia_session";
    private static final String ACTION_START = "uy.enodia.app.START_SESSION";
    private static final String ACTION_STOP = "uy.enodia.app.STOP_SESSION";
    private static final long GUIDE_CACHE_US = 15_000_000;
    private static final int NOTIFICATION = 17;

    private final IBinder binder = new LocalBinder();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final LinkedHashMap<String, JSONObject> journal = new LinkedHashMap<>();
    private final LocationListener positions = new LocationListener() {
        @Override public void onLocationChanged(Location location) {
            if (mode != Mode.MAPPING || session == null) return;
            long fixed = location.getElapsedRealtimeNanos() / 1_000;
            long now = elapsedMicros();
            long wall = System.currentTimeMillis();
            double accuracy = location.hasAccuracy() ? location.getAccuracy() : -1;
            work(() -> session.callAttr("gps", location.getLatitude(), location.getLongitude(),
                    accuracy, fixed, now, wall).toBoolean(), written -> {
                if (written && mode == Mode.MAPPING) {
                    fixes++;
                    publish();
                }
            });
        }
        @Override public void onStatusChanged(String provider, int state, Bundle extras) { }
        @Override public void onProviderEnabled(String provider) { }
        @Override public void onProviderDisabled(String provider) {
            if (mode == Mode.MAPPING) fail("El GPS se desactivó. Volvé a activarlo para seguir mapeando.");
        }
    };

    private WifiManager wifi;
    private LocationManager gps;
    private WifiScanner scanner;
    private Listener listener;
    private Mode mode = Mode.IDLE;
    private PyObject session;
    private boolean receiving;
    private boolean readingWifi;
    private boolean mapping;
    private int scans;
    private int fixes;
    private int networks;
    private String guideStatus = "Esperando una lectura Wi-Fi";
    private String radioStatus = "";
    private boolean radioThrottled;
    private String association = "";
    private String mapId;
    private String page;
    private String position;
    private String error;

    public final class LocalBinder extends Binder {
        SessionService service() { return SessionService.this; }
    }

    public static void start(Context context, boolean mapping, String mapId) {
        Intent intent = new Intent(context, SessionService.class)
                .setAction(ACTION_START)
                .putExtra("mapping", mapping)
                .putExtra("map_id", mapId);
        if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent);
        else context.startService(intent);
    }

    @Override public void onCreate() {
        super.onCreate();
        wifi = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
        gps = (LocationManager) getSystemService(LOCATION_SERVICE);
        scanner = new WifiScanner(this, wifi, this);
        if (Build.VERSION.SDK_INT >= 26) {
            var channel = new NotificationChannel(CHANNEL, "Sesión de Enodia",
                    NotificationManager.IMPORTANCE_LOW);
            channel.setDescription("Escaneo Wi-Fi y ubicación durante Mapear o Guiarme");
            getSystemService(NotificationManager.class).createNotificationChannel(channel);
        }
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopSession();
            return START_NOT_STICKY;
        }
        boolean requestedMapping = intent != null && intent.getBooleanExtra("mapping", false);
        foreground(requestedMapping);
        if (intent != null && ACTION_START.equals(intent.getAction())) {
            begin(requestedMapping, intent.getStringExtra("map_id"));
        }
        return START_NOT_STICKY;
    }

    @Override public IBinder onBind(Intent intent) { return binder; }

    @Override public void onDestroy() {
        stopSensors();
        worker.shutdownNow();
        super.onDestroy();
    }

    public void setListener(Listener next) {
        listener = next;
        publish();
    }

    public void clearListener(Listener previous) {
        if (listener == previous) listener = null;
    }

    private void foreground(boolean isMapping) {
        boolean guide = !isMapping;
        String title = guide ? "Enodia está guiándote" : "Enodia está mapeando";
        String detail = guide ? "Comparando redes Wi-Fi con el mapa" : "Registrando GPS y redes Wi-Fi";
        Intent open = new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent content = PendingIntent.getActivity(this, 0, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent stop = new Intent(this, SessionService.class).setAction(ACTION_STOP);
        PendingIntent stopAction = PendingIntent.getService(this, 1, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL) : new Notification.Builder(this);
        Notification notification = builder.setSmallIcon(android.R.drawable.ic_menu_mylocation)
                .setContentTitle(title).setContentText(detail).setContentIntent(content)
                .addAction(android.R.drawable.ic_media_pause, "Terminar", stopAction)
                .setOngoing(true).build();
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIFICATION, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
        } else {
            startForeground(NOTIFICATION, notification);
        }
    }

    private void begin(boolean requestedMapping, String requestedMap) {
        if (mode != Mode.IDLE) return;
        mode = Mode.STARTING;
        mapping = requestedMapping;
        mapId = requestedMap;
        page = position = error = null;
        scans = fixes = networks = 0;
        guideStatus = "Esperando una lectura Wi-Fi";
        association = "";
        journal.clear();
        publish();
        long started = elapsedMicros();
        work(() -> {
            if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
            PyObject module = Python.getInstance().getModule("enodia.android");
            session = mapping ? module.callAttr("Capture", getFilesDir().getAbsolutePath(), started)
                    : module.callAttr("Guide", getFilesDir().getAbsolutePath(),
                            Math.max(0, started - GUIDE_CACHE_US), mapId);
            return mapping ? null : session.callAttr("preview").toString();
        }, preview -> {
            mode = mapping ? Mode.MAPPING : Mode.GUIDING;
            page = preview;
            startSensors();
            publish();
        });
    }

    public void stopSession() {
        if (mode == Mode.IDLE || mode == Mode.FINISHING || mode == Mode.STARTING) {
            if (mode == Mode.STARTING) fail("La sesión todavía se estaba preparando.");
            return;
        }
        Mode previous = mode;
        stopSensors();
        if (previous == Mode.MAPPING) {
            mode = Mode.FINISHING;
            publish();
            work(() -> session.callAttr("finish").toString(), html -> {
                session = null;
                mode = Mode.IDLE;
                page = html;
                position = null;
                finishForeground();
                publish();
                stopSelf();
            });
        } else {
            session = null;
            mode = Mode.IDLE;
            page = null;
            position = null;
            finishForeground();
            publish();
            stopSelf();
        }
    }

    private void startSensors() {
        try {
            receiving = true;
            if (mode == Mode.MAPPING) {
                if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                        != PackageManager.PERMISSION_GRANTED) {
                    throw new SecurityException("Falta el permiso de ubicación precisa.");
                }
                gps.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1_000, 0, positions);
            }
            scanner.start();
        } catch (SecurityException | IllegalArgumentException problem) {
            fail(problem.getMessage() == null ? "No se pudieron iniciar los sensores." : problem.getMessage());
        }
    }

    private void stopSensors() {
        receiving = false;
        if (scanner != null) scanner.stop();
        if (gps != null) gps.removeUpdates(positions);
    }

    @Override public void results(String payload, long now, long wall, String connection) {
        association = connection;
        receiveScan(payload, now, wall);
    }

    @Override public void status(String text, boolean throttled) {
        radioStatus = text;
        radioThrottled = throttled;
        publish();
    }

    @Override public void failed(Exception problem) {
        fail(problem.getMessage() == null ? "Falló la lectura Wi-Fi." : problem.getMessage());
    }

    private void receiveScan(String payload, long now, long wall) {
        if (!receiving || readingWifi || session == null) return;
        readingWifi = true;
        Mode source = mode;
        work(() -> {
            PyObject answer = source == Mode.GUIDING
                    ? session.callAttr("observe", payload, now, wall, true)
                    : session.callAttr("observe", payload, now, wall);
            if (answer == null || source == Mode.MAPPING && answer.toInt() == 0) {
                return new ScanResult(null, null, null);
            }
            String snapshot = session.get("wifi").callAttr("snapshot").toString();
            String currentPosition = source == Mode.GUIDING ? answer.toString() : null;
            String currentStatus = source == Mode.GUIDING ? session.get("status").toString() : null;
            return new ScanResult(currentPosition, currentStatus, snapshot);
        }, result -> {
            readingWifi = false;
            if (source != mode || result.snapshot() == null) return;
            position = result.position();
            if (result.status() != null) guideStatus = result.status();
            try {
                JSONObject scan = new JSONObject(result.snapshot());
                scanner.markReading(scan.optLong("timestamp"));
                JSONArray seen = scan.optJSONArray("networks");
                networks = seen == null ? 0 : seen.length();
                if (seen != null) {
                    for (int i = 0; i < seen.length(); i++) {
                        JSONObject network = seen.optJSONObject(i);
                        if (network != null) journal.put(network.optString("bssid"), network);
                    }
                }
            } catch (JSONException malformed) {
                fail("La lectura Wi-Fi devolvió datos inválidos.");
                return;
            }
            scans++;
            publish();
        });
    }

    private record ScanResult(String position, String status, String snapshot) { }

    private void fail(String message) {
        Log.w(TAG, message);
        error = message;
        stopSensors();
        mode = Mode.IDLE;
        session = null;
        finishForeground();
        publish();
        stopSelf();
    }

    private void finishForeground() {
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE);
        else stopForeground(true);
    }

    private void publish() {
        if (listener == null) return;
        JSONArray saved = new JSONArray();
        for (JSONObject item : journal.values()) saved.put(item);
        String status = switch (mode) {
            case IDLE -> error == null ? "" : "La operación quedó incompleta.";
            case STARTING -> "Preparando la sesión…";
            case MAPPING -> "Escaneos nuevos: " + scans + " · GPS: " + fixes
                    + " · Redes en el último escaneo: " + networks;
            case GUIDING -> "Escaneos nuevos: " + scans + "\n" + guideStatus;
            case FINISHING -> "Buscando calles y armando el mapa…";
        };
        Snapshot snapshot = new Snapshot(
                mode.name(), status, radioStatus, association, radioThrottled, scans, fixes, networks,
                guideStatus, page, position, saved.toString(), error);
        Listener target = listener;
        main.post(() -> { if (listener == target) target.changed(snapshot); });
    }

    private <T> void work(Callable<T> operation, Consumer<T> done) {
        worker.execute(() -> {
            try {
                T answer = operation.call();
                main.post(() -> done.accept(answer));
            } catch (Exception problem) {
                main.post(() -> fail(problem.getMessage() == null
                        ? "No se pudo completar la sesión." : problem.getMessage()));
            }
        });
    }

    private static long elapsedMicros() {
        return SystemClock.elapsedRealtimeNanos() / 1_000;
    }
}
