package uy.enodia.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.content.ServiceConnection;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.location.LocationManager;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.concurrent.Callable;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class MainActivity extends Activity {
    private enum Mode { IDLE, BUSY, MAP, GUIDE }

    private static final int LOCATION_PERMISSION = 1;
    private static final int IMPORT_MAP = 2;
    private static final int EXPORT_MAP = 3;
    private static final String TAG = "Enodia";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final LinkedHashMap<String, JSONObject> journal = new LinkedHashMap<>();
    private Mode mode = Mode.IDLE;
    private Mode deferredMode;
    private String deferredMap;
    private int scans;
    private int fixes;
    private int networks;
    private String guideStatus;
    private WifiManager wifi;
    private LocationManager gps;
    private SessionService sessionService;
    private boolean bound;
    private String displayedPage;
    private String lastSessionError;
    private TextView status;
    private TextView radioStatus;
    private TextView association;
    private TextView journalText;
    private Button mapButton;
    private Button guideButton;
    private Button libraryButton;
    private Button journalButton;
    private Button scanSettings;
    private Button stopButton;
    private WebView map;
    private int guidePageNumber;
    private String guideUrl;
    private String pendingGuideUpdate;
    private boolean guidePageReady;
    private String data;
    private String pendingExport;
    private String pendingExportName;
    private final SessionService.Listener sessionListener = this::sessionChanged;
    private final ServiceConnection connection = new ServiceConnection() {
        @Override public void onServiceConnected(ComponentName name, android.os.IBinder binder) {
            sessionService = ((SessionService.LocalBinder) binder).service();
            sessionService.setListener(sessionListener);
        }
        @Override public void onServiceDisconnected(ComponentName name) {
            sessionService = null;
            bound = false;
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        wifi = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
        gps = (LocationManager) getSystemService(LOCATION_SERVICE);
        data = getFilesDir().getAbsolutePath();

        var layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int padding = Math.round(16 * getResources().getDisplayMetrics().density);
        layout.setPadding(padding, padding, padding, padding);
        var title = new TextView(this);
        title.setText("Enodia");
        title.setTextSize(26);
        title.setTypeface(null, Typeface.BOLD);
        layout.addView(title);

        var buttons = new LinearLayout(this);
        mapButton = button("Mapear", view -> chooseWalk());
        guideButton = button("Guiarme", view -> chooseMap(true));
        libraryButton = button("Mapas", view -> chooseMap(false));
        journalButton = button("Redes", view -> showJournal());
        stopButton = button("Terminar", view -> stop());
        buttons.addView(mapButton, new LinearLayout.LayoutParams(0, -2, 1));
        buttons.addView(guideButton, new LinearLayout.LayoutParams(0, -2, 1));
        buttons.addView(libraryButton, new LinearLayout.LayoutParams(0, -2, 1));
        buttons.addView(stopButton, new LinearLayout.LayoutParams(0, -2, 1));
        buttons.addView(journalButton, new LinearLayout.LayoutParams(0, -2, 1));
        layout.addView(buttons);

        status = new TextView(this);
        status.setTextSize(16);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        layout.addView(status);
        radioStatus = new TextView(this);
        layout.addView(radioStatus);
        association = new TextView(this);
        layout.addView(association);
        scanSettings = button("Opciones de escaneo Wi-Fi", view -> showScanSettings());
        layout.addView(scanSettings);
        layout.addView(button("Importar mapa", view -> importMap()));

        map = new WebView(this);
        map.getSettings().setJavaScriptEnabled(true); // The bundled map's zoom and pan controls.
        map.getSettings().setAllowFileAccess(false);
        map.getSettings().setAllowContentAccess(false);
        map.getSettings().setBlockNetworkLoads(true);
        map.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                if (mode != Mode.GUIDE || guideUrl == null || !guideUrl.equals(url)) return;
                guidePageReady = true;
                if (pendingGuideUpdate != null) {
                    String update = pendingGuideUpdate;
                    pendingGuideUpdate = null;
                    updateGuidePage(update);
                }
            }
        });
        map.setVisibility(View.GONE);
        layout.addView(map, new LinearLayout.LayoutParams(-1, 0, 1));

        setContentView(layout);
        showMode(Mode.IDLE, "Mapeá un recorrido con GPS y Wi-Fi, o ubicate con el mapa guardado.");
    }

    @Override protected void onStart() {
        super.onStart();
        if (!bound) {
            bound = bindService(new Intent(this, SessionService.class), connection, BIND_AUTO_CREATE);
        }
    }

    @Override protected void onStop() {
        if (bound) {
            if (sessionService != null) sessionService.clearListener(sessionListener);
            unbindService(connection);
            bound = false;
            sessionService = null;
        }
        super.onStop();
    }

    @Override protected void onDestroy() {
        worker.shutdown();
        map.destroy();
        super.onDestroy();
    }

    private Button button(String title, View.OnClickListener click) {
        var button = new Button(this);
        button.setText(title);
        button.setAllCaps(false);
        button.setOnClickListener(click);
        return button;
    }

    private void showMode(Mode next, String message) {
        mode = next;
        boolean active = next == Mode.MAP || next == Mode.GUIDE;
        mapButton.setVisibility(active ? View.GONE : View.VISIBLE);
        guideButton.setVisibility(active ? View.GONE : View.VISIBLE);
        libraryButton.setVisibility(active ? View.GONE : View.VISIBLE);
        stopButton.setVisibility(active ? View.VISIBLE : View.GONE);
        journalButton.setVisibility(active ? View.VISIBLE : View.GONE);
        radioStatus.setVisibility(active ? View.VISIBLE : View.GONE);
        association.setVisibility(active ? View.VISIBLE : View.GONE);
        scanSettings.setVisibility(View.GONE);
        stopButton.setText(next == Mode.MAP ? "Terminar y crear mapa" : "Terminar");
        mapButton.setEnabled(next == Mode.IDLE);
        guideButton.setEnabled(next == Mode.IDLE);
        libraryButton.setEnabled(next == Mode.IDLE);
        status.setText(message);
        radioStatus.setText("");
    }

    private void sessionChanged(SessionService.Snapshot snapshot) {
        Mode next = switch (snapshot.mode()) {
            case "MAPPING" -> Mode.MAP;
            case "GUIDING" -> Mode.GUIDE;
            case "STARTING", "FINISHING" -> Mode.BUSY;
            default -> Mode.IDLE;
        };
        if (next != mode && !(next == Mode.IDLE && mode == Mode.IDLE
                && snapshot.page() == null && snapshot.error() == null)) {
            showMode(next, snapshot.status());
        } else if (!snapshot.status().isEmpty()) {
            status.setText(snapshot.status());
        }
        radioStatus.setText(snapshot.radio());
        association.setText(snapshot.association());
        scanSettings.setVisibility(snapshot.throttled() && Build.VERSION.SDK_INT >= 29
                ? View.VISIBLE : View.GONE);
        scans = snapshot.scans();
        fixes = snapshot.fixes();
        networks = snapshot.networks();
        guideStatus = snapshot.guideStatus();
        journal.clear();
        try {
            JSONArray seen = new JSONArray(snapshot.journal());
            for (int i = 0; i < seen.length(); i++) {
                JSONObject network = seen.optJSONObject(i);
                if (network != null) journal.put(network.optString("bssid"), network);
            }
        } catch (org.json.JSONException malformed) {
            Log.w(TAG, "Invalid network journal from the session service", malformed);
        }
        journalButton.setText(journal.isEmpty() ? "Redes" : "Redes · " + journal.size());
        if (journalText != null) journalText.setText(formatNetworks(journal.values()));

        if (snapshot.page() != null && !snapshot.page().equals(displayedPage)) {
            displayedPage = snapshot.page();
            if (next == Mode.GUIDE) showGuidePage(snapshot.page());
            else showPage(snapshot.page());
        }
        if (next == Mode.GUIDE && snapshot.position() != null) {
            updateGuidePage(snapshot.position());
        }
        if (snapshot.error() != null && !snapshot.error().equals(lastSessionError)) {
            lastSessionError = snapshot.error();
            alert(snapshot.error());
        }
    }

    private void chooseWalk() {
        showMode(Mode.BUSY, "Abriendo el registro de recorridos…");
        work(() -> engine("android").callAttr("pending_walk", data) != null, found -> {
            showMode(Mode.IDLE, "");
            if (found) {
                new AlertDialog.Builder(this)
                        .setTitle("Hay un recorrido pendiente")
                        .setItems(new String[]{"Crear mapa del recorrido pendiente", "Mapear un recorrido nuevo"},
                                (dialog, which) -> {
                                    if (which == 0) {
                                        finishMap(() -> engine("android").callAttr("retry_map", data).toString());
                                    }
                                    else start(Mode.MAP, null);
                                })
                        .setNegativeButton("Cancelar", null)
                        .show();
            } else {
                start(Mode.MAP, null);
            }
        });
    }

    private void chooseMap(boolean guiding) {
        showMode(Mode.BUSY, "Abriendo mapas guardados…");
        work(() -> new JSONArray(engine("android_maps").callAttr("list_maps", data).toString()), maps -> {
            showMode(Mode.IDLE, "Elegí un mapa guardado.");
            if (maps.length() == 0) {
                showMode(Mode.IDLE, "Primero creá un mapa con Mapear.");
                return;
            }
            if (guiding && maps.length() == 1) {
                start(Mode.GUIDE, maps.optJSONObject(0).optString("id"));
                return;
            }
            String[] names = new String[maps.length()];
            for (int i = 0; i < names.length; i++) {
                JSONObject saved = maps.optJSONObject(i);
                names[i] = saved.optString("name");
                if (saved.optInt("walks") > 1) names[i] += " (" + saved.optInt("walks") + " recorridos)";
            }
            var picker = new AlertDialog.Builder(this).setTitle(guiding ? "Guiarme con" : "Mapas guardados")
                    .setItems(names, (dialog, which) -> {
                        String id = maps.optJSONObject(which).optString("id");
                        if (guiding) start(Mode.GUIDE, id);
                        else savedActions(id, names[which]);
                    })
                    .setNegativeButton("Cerrar", null);
            if (!guiding && maps.length() > 1) {
                picker.setNeutralButton("Combinar", (dialog, which) -> chooseCombination(maps, names));
            }
            picker.show();
        });
    }

    private void savedActions(String id, String name) {
        new AlertDialog.Builder(this).setTitle(name)
                .setItems(new String[]{"Abrir mapa", "Guiarme con este mapa", "Ver redes registradas", "Exportar y compartir"},
                        (dialog, which) -> {
                            switch (which) {
                                case 0 -> openSaved(id, name);
                                case 1 -> start(Mode.GUIDE, id);
                                case 2 -> savedNetworks(id, name);
                                case 3 -> exportMap(id, name);
                            }
                        })
                .setNegativeButton("Cerrar", null).show();
    }

    private void exportMap(String id, String name) {
        showMode(Mode.BUSY, "Preparando el mapa para compartir…");
        String path = new File(getCacheDir(), "enodia-map-share.zip").getAbsolutePath();
        work(() -> engine("android_maps").callAttr("export_saved_map", data, id, path).toString(), ready -> {
            pendingExport = ready;
            pendingExportName = name;
            showMode(Mode.IDLE, "Elegí dónde guardar o compartir el mapa.");
            Intent create = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/zip")
                    .putExtra(Intent.EXTRA_TITLE, safeFilename(name) + ".enodia.zip");
            startActivityForResult(create, EXPORT_MAP);
        });
    }

    private void importMap() {
        Intent open = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("application/zip");
        startActivityForResult(open, IMPORT_MAP);
    }

    private static String safeFilename(String name) {
        String clean = name.replaceAll("[^\\p{L}\\p{N}._-]+", "_").replaceAll("^_+|_+$", "");
        return clean.isEmpty() ? "mapa" : clean;
    }

    private static void copy(InputStream input, OutputStream output) throws java.io.IOException {
        byte[] buffer = new byte[8192];
        int count;
        while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
    }

    @Override protected void onActivityResult(int request, int result, Intent intent) {
        super.onActivityResult(request, result, intent);
        if (result != RESULT_OK || intent == null || intent.getData() == null) return;
        Uri uri = intent.getData();
        if (request == EXPORT_MAP && pendingExport != null) {
            showMode(Mode.BUSY, "Guardando el paquete del mapa…");
            String path = pendingExport;
            pendingExport = null;
            work(() -> {
                try (InputStream input = new FileInputStream(path);
                     OutputStream output = getContentResolver().openOutputStream(uri, "w")) {
                    if (output == null) throw new IllegalStateException("No se pudo abrir el destino.");
                    copy(input, output);
                    return "Mapa exportado y listo para compartir.";
                }
            }, message -> showMode(Mode.IDLE, message));
        } else if (request == IMPORT_MAP) {
            showMode(Mode.BUSY, "Importando mapa…");
            work(() -> {
                File staged = new File(getCacheDir(), "enodia-map-import.zip");
                try (InputStream input = getContentResolver().openInputStream(uri);
                     OutputStream output = new FileOutputStream(staged)) {
                    if (input == null) throw new IllegalStateException("No se pudo leer el archivo.");
                    copy(input, output);
                }
                try {
                    return engine("android_maps").callAttr("import_saved_map", data, staged.getAbsolutePath()).toString();
                } finally {
                    staged.delete();
                }
            }, id -> {
                showMode(Mode.IDLE, "Mapa importado.");
                openSaved(id, "Mapa importado");
            });
        }
    }

    private void openSaved(String id, String name) {
        showMode(Mode.BUSY, "Abriendo mapa…");
        work(() -> engine("android_maps").callAttr("open_map", data, id).toString(), html -> {
            showMode(Mode.IDLE, name);
            showPage(html);
        });
    }

    private void chooseCombination(JSONArray maps, String[] names) {
        boolean[] selected = new boolean[names.length];
        new AlertDialog.Builder(this).setTitle("Elegí los mapas a combinar")
                .setMultiChoiceItems(names, selected, (dialog, index, checked) -> selected[index] = checked)
                .setNegativeButton("Cancelar", null)
                .setPositiveButton("Continuar", (dialog, which) -> {
                    var ids = new JSONArray();
                    for (int i = 0; i < selected.length; i++) {
                        if (selected[i]) ids.put(maps.optJSONObject(i).optString("id"));
                    }
                    if (ids.length() < 2) {
                        alert("Seleccioná al menos dos mapas.");
                        return;
                    }
                    nameCombination(ids.toString());
                }).show();
    }

    private void nameCombination(String ids) {
        var name = new EditText(this);
        name.setHint("Mapa combinado");
        name.setSingleLine(true);
        new AlertDialog.Builder(this).setTitle("Nombre del mapa combinado")
                .setView(name).setNegativeButton("Cancelar", null)
                .setPositiveButton("Guardar", (dialog, which) -> {
                    String title = name.getText().toString();
                    showMode(Mode.BUSY, "Guardando mapas combinados…");
                    work(() -> engine("android_maps").callAttr("merge_maps", data, ids, title).toString(),
                            id -> openSaved(id, "Mapa combinado guardado."));
                }).show();
    }

    private void savedNetworks(String id, String name) {
        showMode(Mode.BUSY, "Abriendo redes registradas…");
        work(() -> {
            var items = new JSONArray(engine("android_maps").callAttr("map_networks", data, id).toString());
            List<JSONObject> networks = new ArrayList<>();
            for (int i = 0; i < items.length(); i++) networks.add(items.getJSONObject(i));
            return formatNetworks(networks);
        }, result -> {
            showMode(Mode.IDLE, name);
            showNetworkList("Redes registradas", result);
        });
    }

    private void showJournal() {
        var dialog = showNetworkList("Redes detectadas", formatNetworks(journal.values()));
        journalText = (TextView) dialog.findViewById(android.R.id.text1);
        dialog.setOnDismissListener(closed -> journalText = null);
    }

    private AlertDialog showNetworkList(String title, String text) {
        var body = new TextView(this);
        body.setId(android.R.id.text1);
        int padding = Math.round(20 * getResources().getDisplayMetrics().density);
        body.setPadding(padding, padding, padding, padding);
        body.setTextSize(15);
        body.setText(text);
        var scroll = new ScrollView(this);
        scroll.addView(body);
        return new AlertDialog.Builder(this).setTitle(title).setView(scroll)
                .setPositiveButton("Cerrar", null).show();
    }

    private static String formatNetworks(Iterable<JSONObject> networks) {
        var list = new StringBuilder();
        for (JSONObject network : networks) {
            if (list.length() > 0) list.append("\n\n");
            String ssid = network.optString("ssid");
            list.append(ssid.trim().isEmpty() ? "Red oculta" : ssid);
            if (network.optBoolean("connected")) list.append(" · Conexión registrada");
            list.append('\n').append(network.optString("bssid", "BSSID desconocido"));
            if (!network.isNull("signal_dbm")) list.append(" · ").append(network.optInt("signal_dbm")).append(" dBm");
            if (!network.isNull("frequency")) list.append(" · ").append(network.optInt("frequency")).append(" MHz");
        }
        return list.length() == 0 ? "Todavía no hay redes registradas." : list.toString();
    }

    private void showScanSettings() {
        boolean developerOptions = Settings.Global.getInt(
                getContentResolver(), Settings.Global.DEVELOPMENT_SETTINGS_ENABLED, 0) == 1;
        String path = "Opciones de desarrollador → Redes → Limitación de escaneo de Wi-Fi";
        String instructions = "En Ajustes, entrá en " + path + " y desactivá ese interruptor.";
        if (!developerOptions) {
            instructions += " En un Samsung, primero abrí Acerca del teléfono o de la tablet → "
                    + "Información de software y tocá siete veces Número de compilación.";
        }
        new AlertDialog.Builder(this).setTitle("Límite de escaneo de Android")
                .setMessage("Con la limitación activa, Android admite hasta cuatro solicitudes en dos minutos. "
                        + instructions)
                .setNegativeButton("Cerrar", null)
                .setPositiveButton(developerOptions ? "Abrir opciones" : "Abrir Ajustes", (dialog, which) -> {
                    try {
                        startActivity(new Intent(developerOptions
                                ? Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS : Settings.ACTION_SETTINGS));
                    } catch (ActivityNotFoundException error) {
                        alert("Buscá «Opciones de desarrollador» en Ajustes de Android.");
                    }
                }).show();
    }

    private void start(Mode requested, String mapId) {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            deferredMode = requested;
            deferredMap = mapId;
            requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION,
                    Manifest.permission.ACCESS_FINE_LOCATION}, LOCATION_PERMISSION);
            return;
        }
        boolean locationOn = Build.VERSION.SDK_INT >= 28 ? gps.isLocationEnabled()
                : gps.isProviderEnabled(LocationManager.GPS_PROVIDER)
                    || gps.isProviderEnabled(LocationManager.NETWORK_PROVIDER);
        if (!wifi.isWifiEnabled() || !locationOn) {
            alert("Activá el Wi-Fi y la ubicación de Android para continuar.");
            return;
        }
        if (requested == Mode.MAP && !gps.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            alert("Mapear requiere que la tablet tenga el GPS disponible y activado.");
            return;
        }

        showMode(Mode.BUSY, "Preparando el recorrido…");
        map.setVisibility(View.GONE);
        scans = fixes = networks = 0;
        guideStatus = "Esperando una lectura Wi-Fi";
        journal.clear();
        journalButton.setText("Redes");
        association.setText("");
        displayedPage = null;
        SessionService.start(this, requested == Mode.MAP, mapId);
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != LOCATION_PERMISSION || deferredMode == null) return;
        Mode requested = deferredMode;
        String mapId = deferredMap;
        deferredMode = null;
        deferredMap = null;
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
            start(requested, mapId);
        } else {
            alert("Android requiere el permiso de ubicación precisa para entregar los resultados Wi-Fi.");
        }
    }

    private void stop() {
        if (sessionService != null) sessionService.stopSession();
    }

    private void finishMap(Callable<String> build) {
        showMode(Mode.BUSY, "Buscando calles en OpenStreetMap y armando el mapa…");
        work(build, html -> {
            showMode(Mode.IDLE, "Mapa guardado. Elegí Guiarme para ubicarte con Wi-Fi.");
            showPage(html);
        });
    }

    private void showPage(String html) {
        guideUrl = null;
        pendingGuideUpdate = null;
        map.setVisibility(View.VISIBLE);
        map.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null);
    }

    private void showGuidePage(String html) {
        guideUrl = "https://enodia.invalid/guide/" + ++guidePageNumber;
        guidePageReady = false;
        pendingGuideUpdate = null;
        map.setVisibility(View.VISIBLE);
        map.loadDataWithBaseURL(guideUrl, html, "text/html", "UTF-8", guideUrl);
    }

    private void updateGuidePage(String html) {
        if (guidePageReady) {
            String update = "window.enodia.updatePosition(JSON.parse(" + JSONObject.quote(html) + "))";
            map.evaluateJavascript(update, null);
        } else {
            pendingGuideUpdate = html;
        }
    }

    private PyObject engine(String module) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
        return Python.getInstance().getModule("enodia." + module);
    }

    private <T> void work(Callable<T> action, Consumer<T> done) {
        worker.execute(() -> {
            try {
                T value = action.call();
                runOnUiThread(() -> {
                    if (!isDestroyed()) done.accept(value);
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (!isDestroyed()) failed(error);
                });
            }
        });
    }

    private void failed(Exception error) {
        Log.w(TAG, "Enodia could not complete the operation", error);
        showMode(Mode.IDLE, "La operación quedó incompleta.");
        alert(error.getMessage() == null ? "No se pudo completar la operación." : error.getMessage());
    }

    private void alert(String text) {
        new AlertDialog.Builder(this).setMessage(text).setPositiveButton("Aceptar", null).show();
    }
}
