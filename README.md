# 🚗 bot_coche — Buscador Continuo y Ranking de Coches Automáticos

Sistema híbrido (**PC Windows + Nube 24/7 con Telegram**) para monitorizar continuamente portales de segunda mano, particulares, compraventas online y concesionarios en toda España (priorizando **Setenil de las Bodegas, Ronda, Málaga y resto de Andalucía**).

## Criterios configurados
- **Presupuesto objetivo**: `< 15.000 €` (al contado).
- **Cambio**: **Automático**.
- **Kilometraje objetivo**: `< 100.000 km`.
- **Equipamiento**: Cámara trasera/360, pantalla táctil, CarPlay/Android Auto o sensores.
- **Uso real**: Tamaño ágil para **Setenil / Ronda**, solvencia en carretera **Ronda ↔ Málaga** y viajes largos, etiqueta DGT (ZBE Málaga) y alertas mecánicas (ej. `1.2 PureTech`, cambios pilotados, precios solo financiados).
- **Regla de excepciones (`> 15.000 €` o `> 100.000 km`)**: Escanea hasta **16.800 €** y **130.000 km**, pero **solo notifica y destaca** una excepción si supera `score >= 78/100`, no tiene alertas mecánicas críticas ni trampa de precio financiado.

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
