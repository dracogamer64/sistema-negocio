from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import psycopg2
from psycopg2.extras import RealDictCursor
import os
from datetime import date

app = FastAPI(title="Sistema Negocio API", version="2.0")

# ══════════════════════════════════════════════════════════════
#   BASE DE DATOS
# ══════════════════════════════════════════════════════════════
def get_db():
    return psycopg2.connect(
        host="postgres",
        database=os.getenv("POSTGRES_DB", "inventario_db"),
        user=os.getenv("POSTGRES_USER", "usuario_ventas"),
        password=os.getenv("POSTGRES_PASSWORD", "password_segura")
    )

# ══════════════════════════════════════════════════════════════
#   MODELOS
# ══════════════════════════════════════════════════════════════
class Producto(BaseModel):
    codigo_barras: str
    nombre: str
    precio_costo: int
    precio_venta: int
    stock: int
    stock_minimo: int = 5
    categoria: str = "General"

class ProductoUpdate(BaseModel):
    nombre: str | None = None
    precio_costo: int | None = None
    precio_venta: int | None = None
    stock: int | None = None
    stock_minimo: int | None = None
    categoria: str | None = None

class AgregarStock(BaseModel):
    cantidad: int

class ItemVenta(BaseModel):
    codigo_barras: str
    cantidad: int

class Venta(BaseModel):
    items: list[ItemVenta]

# ══════════════════════════════════════════════════════════════
#   SALUD
# ══════════════════════════════════════════════════════════════
@app.get("/")
def root():
    return {"status": "Sistema de Ventas Activo 🚀", "version": "2.0"}

# ══════════════════════════════════════════════════════════════
#   PRODUCTOS
# ══════════════════════════════════════════════════════════════
@app.get("/producto/{codigo}")
def leer_producto(codigo: str):
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM productos WHERE codigo_barras = %s", (codigo,))
    prod = cur.fetchone()
    cur.close(); conn.close()
    if not prod:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return prod

@app.get("/productos/")
def listar_productos():
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM productos ORDER BY nombre ASC")
    productos = cur.fetchall()
    cur.close(); conn.close()
    return productos

@app.post("/producto/")
def crear_producto(prod: Producto):
    conn = get_db()
    cur = conn.cursor()
    try:
        # Aseguramos que las columnas nuevas existen (migración automática suave)
        cur.execute("""
            ALTER TABLE productos
            ADD COLUMN IF NOT EXISTS stock_minimo INT DEFAULT 5,
            ADD COLUMN IF NOT EXISTS categoria VARCHAR(100) DEFAULT 'General'
        """)
        cur.execute(
            """INSERT INTO productos
               (codigo_barras, nombre, precio_costo, precio_venta, stock, stock_minimo, categoria)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (prod.codigo_barras, prod.nombre, prod.precio_costo,
             prod.precio_venta, prod.stock, prod.stock_minimo, prod.categoria)
        )
        conn.commit()
        return {"mensaje": f"Producto '{prod.nombre}' creado correctamente"}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.put("/producto/{codigo}")
def actualizar_producto(codigo: str, item: ProductoUpdate):
    conn = get_db()
    cur = conn.cursor()
    try:
        campos, valores = [], []
        if item.nombre        is not None: campos.append("nombre = %s");        valores.append(item.nombre)
        if item.precio_costo  is not None: campos.append("precio_costo = %s");  valores.append(item.precio_costo)
        if item.precio_venta  is not None: campos.append("precio_venta = %s");  valores.append(item.precio_venta)
        if item.stock         is not None: campos.append("stock = %s");         valores.append(item.stock)
        if item.stock_minimo  is not None: campos.append("stock_minimo = %s");  valores.append(item.stock_minimo)
        if item.categoria     is not None: campos.append("categoria = %s");     valores.append(item.categoria)

        if not campos:
            return {"mensaje": "Nada que actualizar"}

        valores.append(codigo)
        cur.execute(f"UPDATE productos SET {', '.join(campos)} WHERE codigo_barras = %s", tuple(valores))
        conn.commit()
        return {"mensaje": f"Producto {codigo} actualizado"}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.delete("/producto/{codigo}")
def eliminar_producto(codigo: str):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM productos WHERE codigo_barras = %s", (codigo,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        conn.commit()
        return {"mensaje": f"Producto {codigo} eliminado"}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.patch("/producto/{codigo}/stock")
def agregar_stock(codigo: str, body: AgregarStock):
    """Suma stock a un producto existente (para reposición)."""
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cur.execute(
            "UPDATE productos SET stock = stock + %s WHERE codigo_barras = %s RETURNING stock, nombre",
            (body.cantidad, codigo)
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        conn.commit()
        return {"mensaje": f"+{body.cantidad} unidades a '{row['nombre']}'", "stock_nuevo": row["stock"]}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()

# ══════════════════════════════════════════════════════════════
#   VENTAS
# ══════════════════════════════════════════════════════════════
@app.post("/vender/")
def procesar_venta(venta: Venta):
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    total_venta = 0
    errores = []

    try:
        for item in venta.items:
            cur.execute(
                "SELECT precio_venta, stock, nombre FROM productos WHERE codigo_barras = %s",
                (item.codigo_barras,)
            )
            prod = cur.fetchone()
            if not prod:
                errores.append(f"Producto {item.codigo_barras} no existe")
                continue
            if prod["stock"] < item.cantidad:
                errores.append(f"Stock insuficiente para '{prod['nombre']}' (disponible: {prod['stock']})")
                continue
            total_venta += prod["precio_venta"] * item.cantidad

        if errores:
            raise HTTPException(status_code=400, detail=", ".join(errores))

        for item in venta.items:
            cur.execute(
                "UPDATE productos SET stock = stock - %s WHERE codigo_barras = %s",
                (item.cantidad, item.codigo_barras)
            )

        cur.execute("INSERT INTO ventas (total) VALUES (%s) RETURNING id", (total_venta,))
        id_venta = cur.fetchone()["id"]

        # Guardar detalle de la venta
        cur.execute("""
            CREATE TABLE IF NOT EXISTS venta_detalle (
                id SERIAL PRIMARY KEY,
                id_venta INT REFERENCES ventas(id),
                codigo_barras VARCHAR(50),
                cantidad INT,
                precio_unitario INT,
                subtotal INT
            )
        """)
        for item in venta.items:
            cur.execute(
                "SELECT precio_venta FROM productos WHERE codigo_barras = %s",
                (item.codigo_barras,)
            )
            precio = cur.fetchone()["precio_venta"]
            cur.execute(
                "INSERT INTO venta_detalle (id_venta, codigo_barras, cantidad, precio_unitario, subtotal) VALUES (%s,%s,%s,%s,%s)",
                (id_venta, item.codigo_barras, item.cantidad, precio, precio * item.cantidad)
            )

        conn.commit()
        return {"mensaje": "Venta exitosa", "id_venta": id_venta, "total": total_venta}

    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.get("/ventas/historial")
def historial_ventas(limite: int = 50):
    """Últimas N ventas con fecha y total."""
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute(
        "SELECT id, total, fecha FROM ventas ORDER BY fecha DESC LIMIT %s",
        (limite,)
    )
    ventas = cur.fetchall()
    cur.close(); conn.close()
    return ventas

@app.get("/ventas/{id_venta}/detalle")
def detalle_venta(id_venta: int):
    """Detalle de una venta específica con productos."""
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    cur.execute("SELECT id, total, fecha FROM ventas WHERE id = %s", (id_venta,))
    venta = cur.fetchone()
    if not venta:
        raise HTTPException(status_code=404, detail="Venta no encontrada")

    cur.execute("""
        SELECT vd.codigo_barras, p.nombre, vd.cantidad, vd.precio_unitario, vd.subtotal
        FROM venta_detalle vd
        LEFT JOIN productos p ON p.codigo_barras = vd.codigo_barras
        WHERE vd.id_venta = %s
    """, (id_venta,))
    items = cur.fetchall()
    cur.close(); conn.close()

    return {"venta": venta, "items": items}

# ══════════════════════════════════════════════════════════════
#   REPORTES
# ══════════════════════════════════════════════════════════════
@app.get("/reportes/ventas")
def reporte_ventas():
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)

    cur.execute("SELECT COALESCE(SUM(total),0) as total, COUNT(*) as n FROM ventas WHERE fecha::date = CURRENT_DATE")
    hoy = cur.fetchone()

    cur.execute("""SELECT COALESCE(SUM(total),0) as total, COUNT(*) as n FROM ventas
                   WHERE date_trunc('month', fecha) = date_trunc('month', CURRENT_DATE)""")
    mes = cur.fetchone()

    cur.execute("""SELECT COALESCE(SUM(total),0) as total, COUNT(*) as n FROM ventas
                   WHERE date_trunc('week', fecha) = date_trunc('week', CURRENT_DATE)""")
    semana = cur.fetchone()

    # Ventas por día últimos 7 días
    cur.execute("""
        SELECT fecha::date as dia, COALESCE(SUM(total),0) as total, COUNT(*) as n
        FROM ventas
        WHERE fecha >= CURRENT_DATE - INTERVAL '6 days'
        GROUP BY dia ORDER BY dia ASC
    """)
    por_dia = cur.fetchall()

    cur.close(); conn.close()
    return {
        "ventas_hoy":   {"total": hoy["total"],    "transacciones": hoy["n"]},
        "ventas_semana":{"total": semana["total"],  "transacciones": semana["n"]},
        "ventas_mes":   {"total": mes["total"],     "transacciones": mes["n"]},
        "por_dia":      [{"dia": str(r["dia"]), "total": r["total"], "n": r["n"]} for r in por_dia],
    }

@app.get("/reportes/stock-bajo")
def stock_bajo():
    """Productos con stock <= stock_minimo."""
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        SELECT codigo_barras, nombre, stock, stock_minimo, categoria
        FROM productos
        WHERE stock <= COALESCE(stock_minimo, 5)
        ORDER BY stock ASC
    """)
    prods = cur.fetchall()
    cur.close(); conn.close()
    return prods
