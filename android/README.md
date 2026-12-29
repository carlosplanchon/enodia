# Enodia para Android · versión de prueba

Buscá **Android preview** en [GitHub Actions](https://github.com/guicod3r/enodia/actions/workflows/android.yml). Abrí una ejecución exitosa de la rama `android-preview`, descargá `enodia-android-apk` en **Artifacts**, extraé el ZIP y abrí el APK en la tablet. Android puede pedirte permiso para instalar desde la aplicación con la que abrís el archivo.

## Prueba en la calle

1. Activá Wi-Fi y ubicación. Abrí Enodia, elegí **Mapear** y concedé ubicación precisa al usar la app.
2. Esperá a que suban los contadores de escaneos nuevos y GPS. Caminá varias cuadras con Enodia visible. Elegí un recorrido que pase por calles con nombre en OpenStreetMap.
3. Tocá **Terminar y crear mapa** cuando haya conexión a Internet. La tablet registra el GPS. Enodia usa la geometría y los nombres de OpenStreetMap para ubicar las lecturas de Wi-Fi sobre las calles recorridas. La consulta a Overpass envía el área aproximada del recorrido. El registro Wi-Fi y el GPS quedan en la tablet. Si la consulta falla, volvé a tocar **Mapear** y elegí el recorrido pendiente para reintentar.
4. En **Mapas** podés volver a abrir tus recorridos, consultar sus redes o elegir **Combinar** para guardar varios juntos. Sobre la misma cuadra, las firmas de cada recorrido quedan disponibles como alternativas. Los recorridos anteriores aparecen automáticamente después de actualizar la app.
5. Tocá **Guiarme**, elegí un mapa y volvé a recorrer una parte. La posición se estima con las redes que se reciben y las firmas del mapa elegido. El círculo azul marca la posición estimada, el ámbar indica una coincidencia provisional y el gris conserva la última posición cuando falta confirmación en una lectura. **Follow me** conserva el zoom cuando se pierde la posición y vuelve a centrar el mapa al recuperarla. La pantalla indica cuántas redes de la lectura aparecen en el mapa. Guiarte funciona sin conexión a Internet. Durante ambos modos, el botón **Redes** muestra el registro de los puntos de acceso detectados y la pantalla indica si la tablet se asoció a una red.

6. En **Mapas**, abrí un mapa y elegí **Exportar y compartir** para guardar un paquete que podés pasar a otra instalación. **Importar mapa** lo añade a la biblioteca de esta tablet. El paquete conserva las firmas y los archivos disponibles del recorrido actual; no depende de una cuenta ni de un servidor. En Linux, `enodia-map list`, `enodia-map export ID archivo.enodia.zip` y `enodia-map import archivo.enodia.zip` usan el mismo paquete.

7. Desde la preview.5, Mapear y Guiarme continúan con la pantalla apagada o al cambiar a otra app. Android muestra una notificación persistente mientras la sesión está activa. Iniciá la sesión con Enodia abierta, dejá Wi-Fi y ubicación activados, y tocá **Terminar** en Enodia cuando vuelvas para cerrar el recorrido o la guía.

Con el límite de Android activo, Enodia pide un escaneo aproximadamente cada 31 segundos y aprovecha los resultados nuevos que Android obtenga entre pedidos. La pantalla muestra la antigüedad de la última lectura y cuándo se vuelve a intentar. Para probar un ritmo más rápido, abrí **Opciones de escaneo Wi-Fi** en Enodia y desactivá **Limitación de búsqueda/escaneo de Wi-Fi** en **Ajustes → Opciones de desarrollador → Redes**. Si en tu Samsung no aparece el menú, tocá siete veces **Número de compilación** en **Ajustes → Acerca del teléfono o de la tablet → Información de software**. [Documentación de Android](https://developer.android.com/develop/connectivity/wifi/wifi-scan#throttling) · [Ayuda de Samsung](https://www.samsung.com/co/support/mobile-devices/turn-on-developer-options-galaxy-phone/)

## Compilar desde el código

Requiere JDK 17, Python 3.11, Gradle 8.10.2 y las herramientas de Android SDK 35. El APK admite Android 8 o superior, con ARM de 32 o 64 bits o x86 de 64 bits. Para que los APKs de Actions se actualicen entre sí y conserven los datos locales, configurá en GitHub los secretos `ENODIA_ANDROID_KEYSTORE_BASE64`, `ENODIA_ANDROID_KEYSTORE_PASSWORD`, `ENODIA_ANDROID_KEY_ALIAS` y `ENODIA_ANDROID_KEY_PASSWORD` con una clave privada persistente. Sin esos secretos, Actions publica una build de prueba firmada por el runner y Android puede exigir reinstalar la app para pasar a otra build.

```sh
sdkmanager 'platforms;android-35' 'build-tools;35.0.0'
gradle -p android assembleDebug lintDebug testDebugUnitTest
```

El APK queda en `android/build/outputs/apk/debug/enodia-android-debug.apk`. Para actualizar una instalación y conservar sus mapas, usá APKs firmados con la misma clave. Cada compilación de GitHub Actions usa la clave de depuración de su propio runner.
