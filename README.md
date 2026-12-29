# 🚗 bot_coche — Buscador Continuo y Ranking de Coches Automáticos

Sistema híbrido (**PC Windows + Nube 24/7 con Telegram**) para monitorizar continuamente portales de segunda mano, particulares, compraventas online y concesionarios en toda España (priorizando **Setenil de las Bodegas, Ronda, Málaga y resto de Andalucía**).

## Criterios configurados
- **Presupuesto objetivo**: `< 15.000 €` (al contado).
- **Cambio**: **Automático**.
- **Kilometraje objetivo**: `< 100.000 km`.
- **Equipamiento**: Cámara trasera/360, pantalla táctil, CarPlay/Android Auto o sensores.
- **Uso real**: Tamaño ágil para **Setenil / Ronda**, solvencia en carretera **Ronda ↔ Málaga** y viajes largos, etiqueta DGT (ZBE Málaga) y alertas mecánicas (ej. `1.2 PureTech`, cambios pilotados, precios solo financiados).
- **Regla de excepciones (`> 15.000 €` o `> 100.000 km`)**: Escanea hasta **16.800 €** y **130.000 km**, pero **solo notifica y destaca** una excepción si supera `score >= 78/100`, no tiene alertas mecánicas críticas ni trampa de precio financiado.

## Cómo decide
1. **Busca** en paralelo en AutoScout24, Coches.com, Renew, Canalcar, Clicars, OcasionPlus, Autos Molière, Autocasión, Autohero, Crestanevada, HR Motor, Flexicar, concesionarios andaluces y Wallapop (cuando lo permite).
2. **Revisa la ficha completa** antes de recomendar: precio al contado y financiado, interés publicado, cambio, daños, plazas y equipamiento. Lo que no se ha podido abrir queda en «Sin revisar» y no genera avisos.
3. **Calcula el precio de mercado** con anuncios del mismo modelo, ajustados por año y kilómetros, y **etiqueta**: 🔥 chollo (≤ −12 %), ✅ buena compra (≤ −5 %), 👍 precio justo, 💸 caro (> +6 %), ⚠️ demasiado barato, 🎣 solo financiado. Siempre sobre el precio **al contado**.
4. **Compara el coste total** de pagar al contado, con un préstamo del banco o con la financiera del vendedor.

Si una web veta al bot (captcha o 403) no se esquiva: aparece como «no permite bots» y se le deja descansar 6 horas. Milanuncios y Coches.net se ofrecen como enlaces para abrirlos a mano.

## Tu presupuesto es privado
El botón **Mi situación** guarda tus números en tu navegador y, en el PC, en `data/perfil.json` (ignorado por git). No se publican. Para usarlos también en el móvil, abre «Mi situación» → «Cargar archivo» con ese `perfil.json`. Si quieres ver tu cuota en los avisos de Telegram, guarda su contenido como secreto `PERFIL_JSON` en GitHub (opcional).

---

## 1. Conectar alertas a tu Telegram (2 minutos)

1. Abre Telegram, busca **`@BotFather`** y envíale `/newbot`.
2. Elige un nombre (ej. `Mi Buscador Coche`) y un usuario acabado en `bot` (ej. `mi_coche_setenil_bot`).
3. Copia el **Token** que te da `@BotFather`.
4. Copia `.env.example` a `.env` y pega el token en `TELEGRAM_BOT_TOKEN=...`.
5. Abre tu bot nuevo en Telegram y envíale un mensaje (`hola`).
6. Ejecuta en la carpeta del proyecto:
   ```powershell
   python -m bot_coche.cli detect-chat-id
   ```
7. Copia el número `CHAT_ID=...` en `.env` dentro de `TELEGRAM_CHAT_ID=...` y prueba:
   ```powershell
   python -m bot_coche.cli test-telegram
   ```

---

## 2. Uso en tu PC (Dashboard Web + Escaneo cada 30 min)

```powershell
python run.py
```
Luego abre en tu navegador: **http://127.0.0.1:8765**

### Autoarranque al encender Windows
```powershell
powershell -ExecutionPolicy Bypass -File .\install_windows_task.ps1
```

### Comandos útiles en consola
- Escaneo puntual sin enviar Telegram: `python -m bot_coche.cli scan --no-notify`
- Escaneo completo con alertas: `python -m bot_coche.cli scan`
- Ver Top 20 en consola: `python -m bot_coche.cli ranking --limit 20`
- Ver solo Andalucía: `python -m bot_coche.cli ranking --andalucia`

---

## 3. Ejecución 24/7 en la Nube Gratis (aunque el PC esté apagado)

1. Sube esta carpeta a un repositorio privado o público en **GitHub**.
2. En GitHub: **Settings → Secrets and variables → Actions → New repository secret**:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Opcional: activa **Settings → Pages → Deploy from branch (`main`, carpeta `/docs`)** para ver tu lista ranking actualizada desde el móvil en cualquier momento.
4. El workflow `.github/workflows/scan.yml` se ejecutará automáticamente cada hora.
