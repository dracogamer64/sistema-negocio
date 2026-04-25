import os
import logging
import requests
import json
import random  # <--- NUEVO: Para generar códigos únicos
import google.generativeai as genai
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    ContextTypes,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters
)

# --- CONFIGURACIÓN ---
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)

TOKEN = os.getenv("TELEGRAM_TOKEN")
BACKEND_URL = os.getenv("BACKEND_URL", "http://backend:8000")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# Configuración del modelo 2.5
generation_config = {
    "temperature": 0.1,
    "response_mime_type": "application/json",
}

try:
    model = genai.GenerativeModel("gemini-2.5-flash", generation_config=generation_config)
except Exception as e:
    logging.error(f"Error cargando modelo: {e}")

TEMP_IMAGES_FOLDER = "/app/temp_images"

# Función de limpieza
def limpiar_respuesta_json(texto):
    return texto.replace("```json", "").replace("```", "").strip()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 **Garen Mayorista (Modo Rápido)**\n\n"
        "Mándame la foto. Leeré los productos y los dejaré listos para guardar.\n"
        "✅ **Arreglo:** Si falta el código, inventaré uno único para que no falle."
    )

async def recibir_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg_procesando = await update.message.reply_text("👀 Leyendo factura... espera.")

    try:
        foto = update.message.photo[-1]
        archivo = await context.bot.get_file(foto.file_id)
        ruta = os.path.join(TEMP_IMAGES_FOLDER, f"{foto.file_id}.jpg")
        os.makedirs(TEMP_IMAGES_FOLDER, exist_ok=True)
        await archivo.download_to_drive(ruta)

        archivo_gemini = genai.upload_file(ruta, mime_type="image/jpeg")

        # Prompt mejorado para buscar columna CODIGO
        prompt = """
        Analiza esta factura chilena (Evercrisp, Costa, etc).
        Busca la tabla de items. Extrae TODOS los productos.
        
        Devuelve una LISTA JSON:
        [
            { "nombre": "Item", "precio_venta": 3500, "cantidad": 5, "codigo_barras": "GENERICO" }
        ]
        
        REGLAS:
        1. PRECIO: Usa TOTAL NETO o PRECIO UNITARIO. Elimina puntos de miles (3.000 -> 3000).
        2. CODIGO: Mira la primera columna (Codigo/SKU). Si existe, úsalo. Si no, pon "GENERICO".
        """

        respuesta = model.generate_content([archivo_gemini, prompt])
        
        texto_limpio = limpiar_respuesta_json(respuesta.text)
        lista_productos = json.loads(texto_limpio)

        if not isinstance(lista_productos, list):
            lista_productos = [lista_productos]

        mensaje_resumen = "📝 **Productos Detectados:**\n\n"
        
        # Procesamiento inteligente de datos
        for i, prod in enumerate(lista_productos):
            costo = int(prod.get('precio_venta', 0))
            prod['precio_costo'] = costo
            prod['precio_venta'] = int(costo * 1.3)
            prod['stock'] = prod.get('cantidad', 1)

            # --- CORRECCIÓN DE CÓDIGO ---
            # Si el código es GENERICO, le agregamos un número random para que NO falle al guardar
            codigo = prod.get('codigo_barras', 'GENERICO')
            if codigo == "GENERICO" or codigo == "":
                codigo = f"GEN-{random.randint(10000, 99999)}"
            prod['codigo_barras'] = codigo
            # -----------------------------
            
            mensaje_resumen += f"{i+1}. **{prod['nombre']}**\n   🆔 {codigo} | 💰 Venta: ${prod['precio_venta']}\n"

        # Guardamos en user_data (Memoria temporal)
        context.user_data['lote_productos'] = lista_productos

        mensaje_resumen += f"\n📦 **Total:** {len(lista_productos)} ítems\n¿Guardar en Base de Datos?"

        teclado = [
            [InlineKeyboardButton(f"✅ Guardar Todo ({len(lista_productos)})", callback_data='guardar_todo')],
            [InlineKeyboardButton("❌ Descartar", callback_data='cancelar')]
        ]
        
        # Borramos el mensaje de "Leyendo..."
        await context.bot.delete_message(chat_id=update.message.chat_id, message_id=msg_procesando.message_id)

        if len(mensaje_resumen) > 4000:
            mensaje_resumen = mensaje_resumen[:4000] + "\n...(cortado)..."
            
        await update.message.reply_text(mensaje_resumen, reply_markup=InlineKeyboardMarkup(teclado), parse_mode='Markdown')

    except Exception as e:
        logging.error(f"Error: {e}")
        await context.bot.edit_message_text(chat_id=update.message.chat_id, message_id=msg_procesando.message_id, text=f"🔥 Error: {e}")

# --- MANEJADOR DE BOTONES (GLOBAL) ---
async def manejar_botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer() # Esto quita el relojito de carga
    
    opcion = query.data

    if opcion == 'cancelar':
        await query.edit_message_text("❌ Lista descartada.")
        context.user_data.clear()

    elif opcion == 'guardar_todo':
        productos = context.user_data.get('lote_productos', [])
        
        if not productos:
            await query.edit_message_text("⚠️ **Sesión Vencida:** No encuentro los datos. Por favor manda la foto de nuevo.")
            return

        await query.edit_message_text(f"🚀 Guardando {len(productos)} productos... (Evitando duplicados)")
        
        exitos = 0
        errores = 0
        
        for prod in productos:
            try:
                # Enviamos al backend
                resp = requests.post(f"{BACKEND_URL}/producto/", json=prod)
                if resp.status_code in [200, 201]:
                    exitos += 1
                else:
                    errores += 1
                    logging.error(f"Fallo backend: {resp.text}")
            except Exception as e:
                errores += 1
                logging.error(f"Error conexión: {e}")
        
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=f"✅ **¡Proceso Terminado!**\n\n💾 Guardados: {exitos}\n⚠️ Fallidos: {errores}\n\n📸 Manda otra foto cuando quieras."
        )
        context.user_data.clear()

if __name__ == '__main__':
    application = ApplicationBuilder().token(TOKEN).build()

    # Usamos manejadores simples (Más robusto que ConversationHandler)
    application.add_handler(CommandHandler('start', start))
    application.add_handler(MessageHandler(filters.PHOTO, recibir_foto))
    application.add_handler(CallbackQueryHandler(manejar_botones))

    print("🤖 Garen V3 (Anti-Bugs) Iniciado...")
    application.run_polling()
