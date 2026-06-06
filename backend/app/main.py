"""
Sistema Negocio API v2.2 + Web UI
CORRECCIONES v2.2:
  1. DELETE /venta/{id_venta} — elimina una venta y su detalle (ON DELETE CASCADE)
  (todas las correcciones anteriores de v2.1 se mantienen)
WEB UI:
  · Mismo estilo visual que InventarioPRO (app_gerencia.py v3)
  · Modo CLARO predeterminado + toggle claro / oscuro
  · Responsive — legible en celular
  · Tabs: Inventario, Reportes, Stock Bajo
  · CRUD completo de productos
"""

from fastapi import FastAPI, HTTPException, Depends, Security
from fastapi.responses import HTMLResponse
from fastapi.security.api_key import APIKeyHeader
from pydantic import BaseModel
import psycopg2
from psycopg2.extras import RealDictCursor
import os
import secrets

app = FastAPI(title="Sistema Negocio API", version="2.2")

# ══════════════════════════════════════════════════════════════
#   AUTENTICACIÓN — API KEY (solo app_caja, web protegida por Cloudflare)
# ══════════════════════════════════════════════════════════════
API_KEY        = os.getenv("API_KEY", "")
api_key_header = APIKeyHeader(name="x-api-key", auto_error=False)

def verificar_key(key: str = Security(api_key_header)):
    if not API_KEY:
        raise HTTPException(status_code=500, detail="API_KEY no configurada en el servidor")
    if not key or not secrets.compare_digest(key, API_KEY):
        raise HTTPException(status_code=401, detail="No autorizado")

AUTH = [Depends(verificar_key)]

# Endpoints SIN auth (usados por la web UI — protegidos por Cloudflare Access)
# Endpoints CON auth (usados por app_caja — protegidos por API key)


# ══════════════════════════════════════════════════════════════
#   BASE DE DATOS
# ══════════════════════════════════════════════════════════════
def get_db():
    return psycopg2.connect(
        host="postgres",
        database=os.getenv("POSTGRES_DB",       "inventario_db"),
        user=os.getenv("POSTGRES_USER",          "usuario_ventas"),
        password=os.getenv("POSTGRES_PASSWORD",  "password_segura")
    )


def migrar_db():
    conn = get_db()
    cur  = conn.cursor()
    try:
        cur.execute("""
            ALTER TABLE productos
            ADD COLUMN IF NOT EXISTS stock_minimo INT         DEFAULT 5,
            ADD COLUMN IF NOT EXISTS categoria    VARCHAR(100) DEFAULT 'General'
        """)
        cur.execute("""
            ALTER TABLE ventas
            ADD COLUMN IF NOT EXISTS monto_recibido INT DEFAULT 0,
            ADD COLUMN IF NOT EXISTS vuelto         INT DEFAULT 0
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS venta_detalle (
                id               SERIAL PRIMARY KEY,
                id_venta         INT REFERENCES ventas(id) ON DELETE CASCADE,
                codigo_barras    VARCHAR(50),
                cantidad         INT,
                precio_unitario  INT,
                subtotal         INT
            )
        """)
        cur.execute("""
            DO $$
            DECLARE cname TEXT;
            BEGIN
                SELECT conname INTO cname FROM pg_constraint
                WHERE conrelid = 'venta_detalle'::regclass
                  AND contype = 'f' AND confdeltype != 'c';
                IF cname IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE venta_detalle DROP CONSTRAINT ' || cname;
                    ALTER TABLE venta_detalle
                        ADD CONSTRAINT venta_detalle_id_venta_fkey
                        FOREIGN KEY (id_venta) REFERENCES ventas(id) ON DELETE CASCADE;
                END IF;
            END $$;
        """)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[WARN] migrar_db: {e}")
    finally:
        cur.close(); conn.close()


migrar_db()


# ══════════════════════════════════════════════════════════════
#   MODELOS
# ══════════════════════════════════════════════════════════════
class Producto(BaseModel):
    codigo_barras:  str
    nombre:         str
    precio_costo:   int
    precio_venta:   int
    stock:          int
    stock_minimo:   int = 5
    categoria:      str = "General"


class ProductoUpdate(BaseModel):
    nombre:        str | None = None
    precio_costo:  int | None = None
    precio_venta:  int | None = None
    stock:         int | None = None
    stock_minimo:  int | None = None
    categoria:     str | None = None


class AgregarStock(BaseModel):
    cantidad: int


class ItemVenta(BaseModel):
    codigo_barras: str
    cantidad:      int


class Venta(BaseModel):
    items:           list[ItemVenta]
    monto_recibido:  int = 0
    vuelto:          int = 0


# ══════════════════════════════════════════════════════════════
#   WEB UI
# ══════════════════════════════════════════════════════════════
HTML_UI = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>InventarioPRO</title>
<style>
/* ── Variables de tema ─────────────────────────────────────── */
:root {
  --bg:      #f4f5fb; --panel:   #eaecf6; --card:    #ffffff; --card2:   #f0f2fa;
  --accent:  #7c3aed; --accentD: #6d28d9; --accentL: #8b5cf6;
  --green:   #059669; --greenD:  #047857;
  --red:     #dc2626; --yellow:  #d97706; --cyan:    #0284c7;
  --text:    #1e293b; --muted:   #64748b; --border:  #dde1ef; --hov:     #e4e6f2;
  --sidebar-w: 240px;
}
[data-theme="dark"] {
  --bg:      #07080f; --panel:   #0d1018; --card:    #13161f; --card2:   #181b26;
  --accent:  #a259ff; --accentD: #7a3fd4; --accentL: #c084fc;
  --green:   #00e676; --greenD:  #00a854;
  --red:     #ff3d5a; --yellow:  #ffb300; --cyan:    #00d4ff;
  --text:    #e8f0fe; --muted:   #44506a; --border:  #1a1e2e; --hov:     #1e2236;
}

/* ── Reset & base ──────────────────────────────────────────── */
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Segoe UI',system-ui,sans-serif;background:var(--bg);color:var(--text);
     display:flex;height:100vh;overflow:hidden;transition:background .25s,color .25s}

/* ── Sidebar ───────────────────────────────────────────────── */
#sidebar{width:var(--sidebar-w);background:var(--panel);display:flex;flex-direction:column;
         flex-shrink:0;height:100vh;overflow-y:auto;transition:transform .3s,background .25s;z-index:100}
#sidebar-header{background:var(--accent);padding:18px 14px;display:flex;align-items:center;
                justify-content:space-between;flex-shrink:0}
#sidebar-header h1{color:#fff;font-size:14px;font-weight:700;white-space:nowrap}
#srv-dot{width:10px;height:10px;border-radius:50%;background:#4a0099;flex-shrink:0}

.sb-section{padding:14px 12px 4px;font-size:10px;font-weight:700;
            color:var(--muted);letter-spacing:.08em}
.kpi-card{background:var(--card);border-radius:10px;margin:3px 12px;
          padding:10px 12px;display:flex;align-items:center;gap:10px;transition:background .25s}
.kpi-icon{font-size:18px}
.kpi-val{font-size:16px;font-weight:700}
.kpi-lbl{font-size:10px;color:var(--muted)}
.sb-sep{height:1px;background:var(--border);margin:12px 14px}

.nav-btn{display:flex;align-items:center;gap:8px;width:calc(100% - 24px);margin:2px 12px;
         padding:10px 14px;border-radius:8px;border:none;cursor:pointer;
         font-family:inherit;font-size:13px;font-weight:500;background:var(--card2);
         color:var(--muted);transition:all .18s;text-align:left}
.nav-btn.active{background:var(--accent);color:#fff}
.nav-btn:hover:not(.active){background:var(--hov);color:var(--text)}

.sb-btn{display:block;width:calc(100% - 24px);margin:2px 12px;padding:9px 14px;
        border-radius:8px;border:none;cursor:pointer;font-family:inherit;font-size:12px;
        background:var(--card);color:var(--text);text-align:left;transition:all .18s}
.sb-btn:hover{background:var(--hov)}
.sb-btn.theme-btn{color:var(--accentL)}
#srv-label{text-align:center;font-size:10px;color:var(--muted);padding:8px 0 14px}

/* ── Contenido principal ────────────────────────────────────── */
#main{flex:1;overflow-y:auto;padding:20px;display:flex;flex-direction:column;gap:12px}
.page-title{font-size:22px;font-weight:700;color:var(--text)}

/* ── Tarjetas / paneles ─────────────────────────────────────── */
.panel{background:var(--panel);border-radius:14px;padding:14px;transition:background .25s}
.card{background:var(--card);border-radius:10px;padding:12px;transition:background .25s}

/* ── Barra de búsqueda ──────────────────────────────────────── */
.search-bar{background:var(--card);border-radius:10px;display:flex;align-items:center;
            padding:0 12px;gap:8px;border:1.5px solid var(--border)}
.search-bar input{flex:1;border:none;background:transparent;padding:10px 4px;
                  font-family:inherit;font-size:13px;color:var(--text);outline:none}
.search-bar input::placeholder{color:var(--muted)}

/* ── Tabla ──────────────────────────────────────────────────── */
.tbl-wrap{overflow-x:auto;border-radius:10px}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:600px}
thead tr{background:var(--border)}
th{padding:10px 10px;text-align:left;font-size:11px;font-weight:700;
   color:var(--muted);white-space:nowrap;cursor:pointer;user-select:none}
th:hover{color:var(--text)}
th.active{color:var(--accentL)}
td{padding:9px 10px;border-bottom:1px solid var(--border);color:var(--text);vertical-align:middle}
tr:last-child td{border-bottom:none}
tr:nth-child(even) td{background:var(--card2)}
tr:nth-child(odd)  td{background:var(--card)}
tr:hover td{background:var(--hov)!important}

/* ── Botones ────────────────────────────────────────────────── */
.btn{display:inline-flex;align-items:center;gap:5px;padding:6px 12px;border-radius:7px;
     border:none;cursor:pointer;font-family:inherit;font-size:12px;font-weight:600;
     transition:all .15s;white-space:nowrap}
.btn-accent{background:var(--accent);color:#fff}
.btn-accent:hover{background:var(--accentD)}
.btn-ghost{background:var(--card2);color:var(--text);border:1px solid var(--border)}
.btn-ghost:hover{background:var(--hov)}
.btn-red:hover{background:var(--red)!important;color:#fff!important}
.btn-green:hover{background:var(--green)!important;color:#000!important}
.btn-sm{padding:4px 9px;font-size:11px}

/* ── Badges de stock ─────────────────────────────────────────── */
.badge{display:inline-block;padding:2px 7px;border-radius:99px;font-size:11px;font-weight:700}
.badge-green{background:#d1fae5;color:var(--green)}
.badge-yellow{background:#fef3c7;color:var(--yellow)}
.badge-red{background:#fee2e2;color:var(--red)}
[data-theme="dark"] .badge-green{background:#064e3b;color:var(--green)}
[data-theme="dark"] .badge-yellow{background:#451a03;color:var(--yellow)}
[data-theme="dark"] .badge-red{background:#450a0a;color:var(--red)}

/* ── KPI grid (reportes) ─────────────────────────────────────── */
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.kpi-big{background:var(--card);border-radius:12px;padding:16px;text-align:center}
.kpi-big .val{font-size:24px;font-weight:700;margin:6px 0 2px}
.kpi-big .lbl{font-size:11px;color:var(--muted)}

/* ── Barras (gráfico) ────────────────────────────────────────── */
#chart-wrap{overflow-x:auto}
.bar-chart{display:flex;align-items:flex-end;gap:6px;height:120px;padding:0 4px}
.bar-col{display:flex;flex-direction:column;align-items:center;gap:3px;flex:1;min-width:28px}
.bar{width:100%;border-radius:4px 4px 0 0;background:var(--accent);
     transition:height .4s;min-height:2px}
.bar-lbl{font-size:9px;color:var(--muted);text-align:center;white-space:nowrap}
.bar-val{font-size:8px;color:var(--text)}

/* ── Stock bajo cards ────────────────────────────────────────── */
.sb-card{background:var(--card);border-radius:10px;padding:12px 16px;
         display:flex;align-items:center;gap:12px;margin-bottom:6px}
.sb-card-info{flex:1}
.sb-card-info b{font-size:14px}
.sb-card-info small{font-size:11px;color:var(--muted)}

/* ── Modal ───────────────────────────────────────────────────── */
.modal-overlay{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:200;
               display:none;align-items:center;justify-content:center;padding:16px}
.modal-overlay.open{display:flex}
.modal{background:var(--bg);border-radius:16px;width:100%;max-width:480px;
       max-height:90vh;overflow-y:auto;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.3)}
.modal-hdr{background:var(--accent);padding:14px 18px;border-radius:16px 16px 0 0;
           display:flex;justify-content:space-between;align-items:center}
.modal-hdr h2{color:#fff;font-size:15px}
.modal-hdr button{background:transparent;border:none;color:#fff;font-size:20px;cursor:pointer;line-height:1}
.modal-body{padding:20px;display:flex;flex-direction:column;gap:14px;flex:1}
.modal-footer{padding:12px 20px;background:var(--panel);border-radius:0 0 16px 16px;
              display:flex;gap:10px;justify-content:flex-end;flex-shrink:0}
.field label{display:block;font-size:12px;font-weight:700;margin-bottom:5px;color:var(--text)}
.field label span{color:var(--accentL)}
.field input,.field select{width:100%;padding:10px 12px;border-radius:8px;
                           border:1.5px solid var(--border);background:var(--card2);
                           color:var(--text);font-family:inherit;font-size:13px;outline:none;transition:.15s}
.field input:focus,.field select:focus{border-color:var(--accent)}

/* ── Toast ───────────────────────────────────────────────────── */
#toast{position:fixed;top:18px;left:50%;transform:translateX(-50%);
       padding:11px 22px;border-radius:12px;font-size:13px;font-weight:700;
       z-index:999;pointer-events:none;opacity:0;transition:opacity .2s;white-space:nowrap}
#toast.show{opacity:1}
#toast.ok{background:var(--green);color:#000}
#toast.err{background:var(--red);color:#fff}

/* ── Hamburger (móvil) ───────────────────────────────────────── */
#ham{display:none;position:fixed;top:12px;left:12px;z-index:300;
     background:var(--accent);border:none;border-radius:8px;padding:8px 10px;cursor:pointer}
#ham span{display:block;width:20px;height:2px;background:#fff;margin:4px 0;border-radius:2px}
#overlay-sb{display:none;position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:99}

/* ── Responsive ──────────────────────────────────────────────── */
@media(max-width:700px){
  body{flex-direction:column}
  #sidebar{position:fixed;left:0;top:0;height:100vh;transform:translateX(-100%)}
  #sidebar.open{transform:translateX(0)}
  #overlay-sb.open{display:block}
  #ham{display:block}
  #main{padding:14px 10px 10px;margin-top:50px}
  .page-title{font-size:18px}
  table{font-size:12px}
  td,th{padding:7px 7px}
  .kpi-big .val{font-size:18px}
}
</style>
</head>
<body>

<!-- Hamburger móvil -->
<button id="ham" onclick="toggleSidebar()"><span></span><span></span><span></span></button>
<div id="overlay-sb" onclick="toggleSidebar()"></div>

<!-- ══ SIDEBAR ══ -->
<nav id="sidebar">
  <div id="sidebar-header">
    <h1>📦&nbsp; INVENTARIO PRO</h1>
    <div id="srv-dot"></div>
  </div>

  <div class="sb-section">RESUMEN</div>
  <div class="kpi-card"><span class="kpi-icon">📦</span>
    <div><div class="kpi-val" id="k-total">—</div><div class="kpi-lbl">Productos</div></div></div>
  <div class="kpi-card"><span class="kpi-icon">💰</span>
    <div><div class="kpi-val" id="k-valor" style="color:var(--cyan)">—</div><div class="kpi-lbl">Valor inv.</div></div></div>
  <div class="kpi-card"><span class="kpi-icon">⚠️</span>
    <div><div class="kpi-val" id="k-bajo" style="color:var(--yellow)">—</div><div class="kpi-lbl">Stock bajo</div></div></div>
  <div class="kpi-card"><span class="kpi-icon">🚫</span>
    <div><div class="kpi-val" id="k-cero" style="color:var(--red)">—</div><div class="kpi-lbl">Sin stock</div></div></div>

  <div class="sb-sep"></div>
  <div class="sb-section">MÓDULOS</div>
  <button class="nav-btn active" id="nav-inventario" onclick="navTo('inventario')">📋&nbsp; Inventario</button>
  <button class="nav-btn"        id="nav-reportes"   onclick="navTo('reportes')">📊&nbsp; Reportes</button>
  <button class="nav-btn"        id="nav-stockbajo"  onclick="navTo('stockbajo')">⚠️&nbsp; Stock Bajo</button>

  <div class="sb-sep"></div>
  <div class="sb-section">ACCIONES</div>
  <button class="sb-btn btn-accent" style="color:#fff;font-weight:700;font-size:13px"
          onclick="abrirModal()">➕&nbsp; Nuevo Producto</button>
  <button class="sb-btn" onclick="cargarProductos()">🔄&nbsp; Actualizar ahora</button>

  <div class="sb-sep"></div>
  <button class="sb-btn theme-btn" id="theme-btn" onclick="toggleTheme()">🌙&nbsp; Modo Oscuro</button>
  <div id="srv-label">…</div>
</nav>

<!-- ══ CONTENIDO PRINCIPAL ══ -->
<main id="main"></main>

<!-- ══ MODAL PRODUCTO ══ -->
<div class="modal-overlay" id="modal-overlay">
  <div class="modal">
    <div class="modal-hdr">
      <h2 id="modal-title">Nuevo Producto</h2>
      <button onclick="cerrarModal()">✕</button>
    </div>
    <div class="modal-body">
      <div class="field"><label>Nombre del Producto <span>*</span></label>
        <input id="f-nombre" type="text" placeholder="Ej: Coca-Cola 1.5L"/></div>
      <div class="field"><label>Código de Barras <span>*</span></label>
        <input id="f-codigo" type="text" placeholder="Ej: 7891234567890"/></div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
        <div class="field"><label>Precio Costo <span>*</span></label>
          <input id="f-costo" type="number" min="0" placeholder="0"/></div>
        <div class="field"><label>Precio Venta <span>*</span></label>
          <input id="f-venta" type="number" min="0" placeholder="0"/></div>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
        <div class="field"><label>Stock Actual <span>*</span></label>
          <input id="f-stock" type="number" min="0" placeholder="0"/></div>
        <div class="field"><label>Stock Mínimo</label>
          <input id="f-minimo" type="number" min="0" placeholder="5"/></div>
      </div>
      <div class="field"><label>Categoría</label>
        <input id="f-cat" type="text" placeholder="General"/></div>
    </div>
    <div class="modal-footer">
      <button class="btn btn-ghost" onclick="cerrarModal()">Cancelar</button>
      <button class="btn btn-accent" onclick="guardarProducto()">💾&nbsp; Guardar</button>
    </div>
  </div>
</div>

<!-- ══ TOAST ══ -->
<div id="toast"></div>

<script>
// ── Estado global ──────────────────────────────────────────────
let productos = [];
let tabActual = 'inventario';
let darkMode  = false;          // CLARO por defecto
let sortKey   = 'nombre';
let sortAsc   = true;
let editCodigo = null;          // null = nuevo, string = editar
let refreshTimer = null;

// ── Utilidades ────────────────────────────────────────────────
const clp = v => {
  const n = Math.round(parseFloat(v) || 0);
  return '$' + n.toString().replace(/\\B(?=(\\d{3})+(?!\\d))/g, '.');
};

const fechaLocal = s => {
  try {
    const dt = new Date(s.replace(' ','T') + (s.includes('T') ? '' : 'Z'));
    return dt.toLocaleString('es-CL',{timeZone:'America/Santiago',year:'numeric',month:'2-digit',day:'2-digit',
                                      hour:'2-digit',minute:'2-digit'});
  } catch { return String(s).slice(0,16); }
};

const $  = id  => document.getElementById(id);
const el = tag => document.createElement(tag);

// ── Toast ─────────────────────────────────────────────────────
let toastTimer;
function toast(msg, ok=true){
  const t = $('toast');
  t.textContent = (ok ? '✔  ' : '✖  ') + msg;
  t.className = 'show ' + (ok ? 'ok' : 'err');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.className = '', 2800);
}

// ── Tema ──────────────────────────────────────────────────────
function toggleTheme(){
  darkMode = !darkMode;
  document.documentElement.setAttribute('data-theme', darkMode ? 'dark' : '');
  $('theme-btn').textContent = darkMode ? '☀️  Modo Claro' : '🌙  Modo Oscuro';
}

// ── Sidebar móvil ─────────────────────────────────────────────
function toggleSidebar(){
  $('sidebar').classList.toggle('open');
  $('overlay-sb').classList.toggle('open');
}

// ── Navegación ────────────────────────────────────────────────
function navTo(tab){
  tabActual = tab;
  ['inventario','reportes','stockbajo'].forEach(k => {
    $('nav-' + k).classList.toggle('active', k === tab);
  });
  renderTab();
  if(window.innerWidth <= 700) toggleSidebar();
}

function renderTab(){
  if(tabActual === 'inventario') renderInventario();
  else if(tabActual === 'reportes') renderReportes();
  else renderStockBajo();
}

// ── Auto-refresh ──────────────────────────────────────────────
function scheduleRefresh(){
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(async () => {
    await cargarProductos(true);
    if(tabActual === 'reportes') await fetchReportes(true);
    scheduleRefresh();
  }, 10000);
}

// ════════ PRODUCTOS ═══════════════════════════════════════════
async function cargarProductos(silent=false){
  try {
    const r = await fetch('/productos/');
    if(r.ok){
      productos = await r.json();
      actualizarKPIs();
      if(tabActual === 'inventario') renderInventario();
      if(!silent) toast(productos.length + ' productos cargados');
    } else {
      if(!silent) toast('Error al cargar productos', false);
    }
  } catch(e) {
    if(!silent) toast('Sin conexión al servidor', false);
  }
  // Estado servidor
  try {
    const rs = await fetch('/');
    const ok = rs.ok;
    $('srv-dot').style.background = ok ? 'var(--green)' : 'var(--red)';
    $('srv-label').textContent    = ok ? '● Servidor OK' : '● Sin conexión';
    $('srv-label').style.color    = ok ? 'var(--green)' : 'var(--red)';
  } catch {
    $('srv-dot').style.background = 'var(--red)';
    $('srv-label').textContent    = '● Sin conexión';
    $('srv-label').style.color    = 'var(--red)';
  }
}

function actualizarKPIs(){
  const t = productos.length;
  const v = productos.reduce((s,p)=>(s + (p.stock||0)*(p.precio_costo||0)),0);
  const b = productos.filter(p=>p.stock>0 && p.stock<=(p.stock_minimo||5)).length;
  const c = productos.filter(p=>p.stock===0).length;
  $('k-total').textContent = t;
  $('k-valor').textContent = clp(v);
  $('k-bajo').textContent  = b;
  $('k-cero').textContent  = c;
}

// ════════ TAB INVENTARIO ══════════════════════════════════════
function renderInventario(){
  const m = $('main');
  m.innerHTML = '';

  // Título + barra
  const topRow = el('div');
  topRow.style.cssText = 'display:flex;align-items:center;gap:12px;flex-wrap:wrap';
  topRow.innerHTML = '<span class="page-title">Inventario</span>';

  const bar = el('div');
  bar.className = 'search-bar';
  bar.style.flex = '1';
  bar.innerHTML = '<span style="font-size:16px">🔍</span>'
    + '<input id="search-inv" placeholder="Buscar nombre, código o categoría…" oninput="filtrarTabla(this.value)"/>';
  topRow.appendChild(bar);
  m.appendChild(topRow);

  const lbl = el('div');
  lbl.id = 'count-lbl';
  lbl.style.cssText = 'font-size:11px;color:var(--muted);margin-bottom:2px';
  m.appendChild(lbl);

  // Tabla
  const panel = el('div');
  panel.className = 'panel';
  const wrap = el('div');
  wrap.className = 'tbl-wrap';
  wrap.id = 'tbl-wrap';
  panel.appendChild(wrap);
  m.appendChild(panel);

  buildTable(productos);
}

let _filtro = '';
function filtrarTabla(q){
  _filtro = q.toLowerCase();
  const filtered = productos.filter(p =>
    (_filtro === '') ||
    (p.nombre||'').toLowerCase().includes(_filtro) ||
    (p.codigo_barras||'').toLowerCase().includes(_filtro) ||
    (p.categoria||'').toLowerCase().includes(_filtro)
  );
  buildTable(filtered);
}

function sortTabla(key){
  if(sortKey === key) sortAsc = !sortAsc; else { sortKey=key; sortAsc=true; }
  filtrarTabla(_filtro);
}

function buildTable(prods){
  const wrap = $('tbl-wrap');
  if(!wrap) return;

  const sorted = [...prods].sort((a,b) => {
    const nums = ['precio_costo','precio_venta','stock','stock_minimo'];
    const av = nums.includes(sortKey) ? (parseFloat(a[sortKey])||0) : String(a[sortKey]||'').toLowerCase();
    const bv = nums.includes(sortKey) ? (parseFloat(b[sortKey])||0) : String(b[sortKey]||'').toLowerCase();
    return sortAsc ? (av>bv?1:-1) : (av<bv?1:-1);
  });

  const cnt = $('count-lbl');
  if(cnt) cnt.textContent = sorted.length + ' producto' + (sorted.length!==1?'s':'');

  const cols = [
    {k:'codigo_barras',  l:'Código',    w:'90px'},
    {k:'nombre',         l:'Nombre',    w:'auto'},
    {k:'categoria',      l:'Categoría', w:'90px'},
    {k:'precio_costo',   l:'Costo',     w:'80px'},
    {k:'precio_venta',   l:'Venta',     w:'80px'},
    {k:'stock',          l:'Stock',     w:'70px'},
    {k:'stock_minimo',   l:'Mínimo',    w:'68px'},
  ];

  const table = el('table');
  const thead = el('thead');
  const htr   = el('tr');
  cols.forEach(c => {
    const th = el('th');
    th.style.width = c.w;
    const arrow = sortKey===c.k ? (sortAsc?' ▲':' ▼') : '';
    th.textContent = c.l + arrow;
    if(sortKey===c.k) th.classList.add('active');
    th.onclick = () => sortTabla(c.k);
    htr.appendChild(th);
  });
  const thAcc = el('th'); thAcc.textContent='Acciones'; thAcc.style.width='200px';
  htr.appendChild(thAcc);
  thead.appendChild(htr);
  table.appendChild(thead);

  const tbody = el('tbody');
  if(sorted.length === 0){
    const tr = el('tr');
    const td = el('td');
    td.colSpan = cols.length + 1;
    td.style.cssText = 'text-align:center;padding:40px;color:var(--muted)';
    td.textContent = 'Sin resultados';
    tr.appendChild(td);
    tbody.appendChild(tr);
  } else {
    sorted.forEach(p => {
      const stock = p.stock || 0;
      const smin  = p.stock_minimo || 5;
      const [badgeClass, ico] = stock === 0 ? ['badge-red','🚫'] :
                                stock <= smin ? ['badge-yellow','⚠'] : ['badge-green','✔'];
      const tr = el('tr');
      [
        [p.codigo_barras||'', 'font-family:Consolas,monospace;font-size:12px'],
        [p.nombre||'', 'font-weight:600'],
        [p.categoria||'—', 'color:var(--muted)'],
        [clp(p.precio_costo), 'color:var(--muted)'],
        [clp(p.precio_venta), 'color:var(--cyan);font-weight:600'],
        ['', ''],
        [smin, 'color:var(--muted)'],
      ].forEach(([val, style], idx) => {
        const td = el('td');
        td.style.cssText = style;
        if(idx === 5){
          td.innerHTML = `<span class="badge ${badgeClass}">${ico} ${stock}</span>`;
        } else {
          td.textContent = val;
        }
        tr.appendChild(td);
      });

      const tdAcc = el('td');
      tdAcc.innerHTML =
        `<button class="btn btn-ghost btn-sm" onclick="editarProducto('${p.codigo_barras}')">✏ Editar</button> ` +
        `<button class="btn btn-ghost btn-sm btn-green" onclick="modalStock('${p.codigo_barras}','${(p.nombre||'').replace(/'/g,"\\'")}')">📦+</button> ` +
        `<button class="btn btn-ghost btn-sm btn-red" onclick="eliminarProducto('${p.codigo_barras}','${(p.nombre||'').replace(/'/g,"\\'")}')">🗑</button>`;
      tr.appendChild(tdAcc);
      tbody.appendChild(tr);
    });
  }
  table.appendChild(tbody);
  wrap.innerHTML = '';
  wrap.appendChild(table);
}

// ════════ MODAL PRODUCTO ══════════════════════════════════════
function abrirModal(datos=null){
  editCodigo = datos ? datos.codigo_barras : null;
  $('modal-title').textContent = datos ? 'Editar Producto' : 'Nuevo Producto';
  $('f-nombre').value  = datos?.nombre        || '';
  $('f-codigo').value  = datos?.codigo_barras || '';
  $('f-codigo').disabled = !!datos;
  $('f-costo').value   = datos?.precio_costo  || '';
  $('f-venta').value   = datos?.precio_venta  || '';
  $('f-stock').value   = datos?.stock         || '';
  $('f-minimo').value  = datos?.stock_minimo  || '';
  $('f-cat').value     = datos?.categoria     || '';
  $('modal-overlay').classList.add('open');
  setTimeout(()=>$('f-nombre').focus(), 100);
}

function cerrarModal(){
  $('modal-overlay').classList.remove('open');
  editCodigo = null;
}

async function guardarProducto(){
  const nombre  = $('f-nombre').value.trim();
  const codigo  = $('f-codigo').value.trim();
  const costo   = parseInt($('f-costo').value) || 0;
  const venta   = parseInt($('f-venta').value) || 0;
  const stock   = parseInt($('f-stock').value) || 0;
  const minimo  = parseInt($('f-minimo').value) || 5;
  const cat     = $('f-cat').value.trim() || 'General';

  if(!nombre || !codigo || !venta){
    toast('Nombre, código y precio de venta son obligatorios', false); return;
  }
  if(venta < costo){
    if(!confirm('Precio de venta es menor al costo. ¿Continuar?')) return;
  }

  const payload = {codigo_barras:codigo, nombre, precio_costo:costo,
                   precio_venta:venta, stock, stock_minimo:minimo, categoria:cat};
  try {
    let r;
    if(editCodigo){
      r = await fetch('/producto/' + editCodigo, {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({nombre, precio_costo:costo, precio_venta:venta,
                              stock, stock_minimo:minimo, categoria:cat})
      });
    } else {
      r = await fetch('/productos/', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify(payload)
      });
    }
    const data = await r.json();
    if(r.ok){ toast(data.mensaje||'Guardado'); cerrarModal(); cargarProductos(); }
    else     { toast('Error: ' + (data.detail||'desconocido'), false); }
  } catch(e){ toast(String(e), false); }
}

function editarProducto(codigo){
  const p = productos.find(x => x.codigo_barras === codigo);
  if(p) abrirModal(p);
}

async function eliminarProducto(codigo, nombre){
  if(!confirm('¿Eliminar "' + nombre + '" definitivamente?')) return;
  try {
    const r = await fetch('/producto/' + codigo, {method:'DELETE'});
    const d = await r.json();
    if(r.ok){ toast(d.mensaje||'Eliminado'); cargarProductos(); }
    else     { toast('Error: ' + (d.detail||''), false); }
  } catch(e){ toast(String(e), false); }
}

// ── Modal agregar stock ────────────────────────────────────────
function modalStock(codigo, nombre){
  const n = prompt('Unidades a sumar a "' + nombre + '":');
  if(n === null) return;
  const cant = parseInt(n);
  if(!cant || cant <= 0){ toast('Ingresa un número positivo', false); return; }
  agregarStock(codigo, cant);
}

async function agregarStock(codigo, cant){
  try {
    const r = await fetch('/producto/' + codigo + '/stock', {
      method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({cantidad: cant})
    });
    const d = await r.json();
    if(r.ok){ toast(d.mensaje||'Stock actualizado'); cargarProductos(); }
    else     { toast('Error: ' + (d.detail||''), false); }
  } catch(e){ toast(String(e), false); }
}

// ════════ TAB REPORTES ════════════════════════════════════════
async function renderReportes(){
  const m = $('main');
  m.innerHTML = '<div class="page-title">Reportes de Ventas</div>'
    + '<div style="color:var(--muted);font-size:13px">Cargando…</div>';
  await fetchReportes();
}

async function fetchReportes(silent=false){
  try {
    const [rRep, rHist] = await Promise.all([
      fetch('/reportes/ventas'),
      fetch('/ventas/historial?limite=80')
    ]);
    const rep  = await rRep.json();
    const hist = await rHist.json();
    renderReportesData(rep, hist);
  } catch(e){
    if(!silent) toast('Error al cargar reportes', false);
  }
}

function renderReportesData(rep, ventas){
  const m = $('main');
  m.innerHTML = '';

  const title = el('div');
  title.className = 'page-title';
  title.textContent = 'Reportes de Ventas';
  m.appendChild(title);

  // KPIs
  const kgrid = el('div');
  kgrid.className = 'kpi-grid';
  [
    {lbl:'Hoy — Ventas',     val:clp(rep.ventas_hoy?.total||0),    sub:rep.ventas_hoy?.transacciones+' transacciones',    col:'var(--green)'},
    {lbl:'Esta Semana',      val:clp(rep.ventas_semana?.total||0),  sub:rep.ventas_semana?.transacciones+' transacciones',  col:'var(--cyan)'},
    {lbl:'Este Mes',         val:clp(rep.ventas_mes?.total||0),     sub:rep.ventas_mes?.transacciones+' transacciones',     col:'var(--accent)'},
  ].forEach(({lbl,val,sub,col}) => {
    const c = el('div'); c.className='kpi-big';
    c.innerHTML = `<div class="lbl">${lbl}</div><div class="val" style="color:${col}">${val}</div>
                   <div style="font-size:11px;color:var(--muted)">${sub}</div>`;
    kgrid.appendChild(c);
  });
  m.appendChild(kgrid);

  // Gráfico por día
  if(rep.por_dia && rep.por_dia.length){
    const panel = el('div'); panel.className='panel';
    const lbl2 = el('div');
    lbl2.style.cssText='font-size:12px;font-weight:700;color:var(--text);margin-bottom:10px';
    lbl2.textContent='VENTAS POR DÍA (7 días)';
    panel.appendChild(lbl2);

    const chartWrap = el('div'); chartWrap.id='chart-wrap';
    const chart = el('div'); chart.className='bar-chart';
    const maxV = Math.max(...rep.por_dia.map(d=>d.total), 1);
    rep.por_dia.forEach(d => {
      const pct = Math.max(d.total/maxV, 0.015);
      const col = el('div'); col.className='bar-col';
      col.innerHTML =
        `<div class="bar-val">${clp(d.total)}</div>` +
        `<div class="bar" style="height:${Math.round(pct*100)}px"></div>` +
        `<div class="bar-lbl">${d.dia.slice(5)}</div>`;
      chart.appendChild(col);
    });
    chartWrap.appendChild(chart);
    panel.appendChild(chartWrap);
    m.appendChild(panel);
  }

  // Listado de ventas
  const panel2 = el('div'); panel2.className='panel';
  const lbl3=el('div');
  lbl3.style.cssText='font-size:12px;font-weight:700;color:var(--text);margin-bottom:10px';
  lbl3.textContent = 'LISTADO DE VENTAS (' + ventas.length + ')';
  panel2.appendChild(lbl3);

  if(!ventas.length){
    const emp=el('div');emp.style.cssText='color:var(--muted);padding:20px 0;font-size:13px';
    emp.textContent='Sin ventas registradas';panel2.appendChild(emp);
  } else {
    const wrap2=el('div');wrap2.className='tbl-wrap';
    const table2=el('table');
    table2.innerHTML=`<thead><tr>
      <th style="width:46px">#</th>
      <th>Fecha</th>
      <th style="width:110px">Recibido</th>
      <th style="width:90px">Vuelto</th>
      <th style="width:110px">Total</th>
      <th style="width:170px">Acciones</th>
    </tr></thead>`;
    const tb2=el('tbody');
    ventas.forEach((v,i)=>{
      const tr2=el('tr');
      tr2.innerHTML=
        `<td style="font-family:Consolas,monospace;font-weight:700;color:var(--accent)">#${v.id}</td>
         <td style="color:var(--muted)">${fechaLocal(v.fecha||'')}</td>
         <td style="color:var(--muted)">${clp(v.monto_recibido||0)}</td>
         <td style="color:var(--yellow)">${clp(v.vuelto||0)}</td>
         <td style="color:var(--green);font-weight:700">${clp(v.total||0)}</td>
         <td>
           <button class="btn btn-ghost btn-sm" onclick="verDetalleVenta(${v.id})">👁 Ver</button>
           <button class="btn btn-ghost btn-sm btn-red" onclick="borrarVenta(${v.id})">🗑 Borrar</button>
         </td>`;
      tb2.appendChild(tr2);
    });
    table2.appendChild(tb2);wrap2.appendChild(table2);panel2.appendChild(wrap2);
  }
  m.appendChild(panel2);
}

async function borrarVenta(id){
  if(!confirm('¿Eliminar la venta #' + id + '? Esta acción no se puede deshacer.')) return;
  try {
    const r = await fetch('/venta/' + id, {method:'DELETE'});
    const d = await r.json();
    if(r.ok){ toast('Venta #' + id + ' eliminada'); fetchReportes(); }
    else     { toast('Error: ' + (d.detail||''), false); }
  } catch(e){ toast(String(e), false); }
}

async function verDetalleVenta(id){
  try {
    const r = await fetch('/ventas/' + id + '/detalle');
    const d = await r.json();
    if(!r.ok){ toast('Error al cargar detalle', false); return; }
    const v     = d.venta || {};
    const items = d.items || [];
    let html = `<b>Fecha:</b> ${fechaLocal(v.fecha||'')} &nbsp;|&nbsp;
                <b style="color:var(--green)">Total: ${clp(v.total)}</b> &nbsp;|&nbsp;
                Recibido: ${clp(v.monto_recibido)} &nbsp;|&nbsp;
                Vuelto: ${clp(v.vuelto)}<br><br>`;
    if(items.length){
      html += '<table style="width:100%;font-size:12px"><thead><tr>'
        + '<th>Producto</th><th>Cant.</th><th>Precio u.</th><th>Subtotal</th></tr></thead><tbody>';
      items.forEach(it=>{
        html += `<tr><td>${it.nombre||it.codigo_barras}</td><td>${it.cantidad}</td>
                 <td>${clp(it.precio_unitario)}</td><td style="color:var(--green)">${clp(it.subtotal)}</td></tr>`;
      });
      html += '</tbody></table>';
    } else {
      html += '<span style="color:var(--muted)">Sin detalle registrado</span>';
    }
    alert('Detalle Venta #' + id + '\\n\\n(Ver la tabla en consola o implementar modal)');
    // Para producción: abrir modal con html
    mostrarModalDetalle(id, html);
  } catch(e){ toast(String(e), false); }
}

function mostrarModalDetalle(id, html){
  let ov = document.querySelector('#det-overlay');
  if(!ov){
    ov = el('div');
    ov.id='det-overlay';
    ov.className='modal-overlay';
    ov.innerHTML=`<div class="modal" style="max-width:600px">
      <div class="modal-hdr"><h2 id="det-title"></h2><button onclick="document.querySelector('#det-overlay').classList.remove('open')">✕</button></div>
      <div class="modal-body" id="det-body" style="overflow-x:auto"></div>
      <div class="modal-footer"><button class="btn btn-accent" onclick="document.querySelector('#det-overlay').classList.remove('open')">Cerrar</button></div>
    </div>`;
    document.body.appendChild(ov);
  }
  document.querySelector('#det-title').textContent = 'Detalle Venta #' + id;
  document.querySelector('#det-body').innerHTML = html;
  ov.classList.add('open');
}

// ════════ TAB STOCK BAJO ══════════════════════════════════════
async function renderStockBajo(){
  const m = $('main');
  m.innerHTML = '<div class="page-title">Productos con Stock Bajo</div>'
    + '<div style="color:var(--muted);font-size:13px">Cargando…</div>';
  try {
    const r = await fetch('/reportes/stock-bajo');
    const prods = r.ok ? await r.json() : [];
    m.innerHTML = '';
    const title = el('div'); title.className='page-title';
    title.textContent='Productos con Stock Bajo'; m.appendChild(title);

    if(!prods.length){
      const ok=el('div');ok.style.cssText='font-size:18px;font-weight:700;color:var(--green);padding:40px 0';
      ok.textContent='✅  Todo el stock está OK'; m.appendChild(ok); return;
    }
    const panel=el('div'); panel.className='panel';
    prods.forEach(p=>{
      const stock=p.stock||0;
      const ico  = stock===0?'🚫':'⚠️';
      const col  = stock===0?'var(--red)':'var(--yellow)';
      const c=el('div'); c.className='sb-card';
      c.innerHTML=
        `<span style="font-size:22px">${ico}</span>
         <div class="sb-card-info">
           <b>${p.nombre}</b>
           <br><small>${p.codigo_barras} · ${p.categoria||'—'}</small>
         </div>
         <div style="text-align:right;min-width:80px">
           <div style="font-size:18px;font-weight:700;color:${col}">Stock: ${stock}</div>
           <div style="font-size:11px;color:var(--muted)">Mín: ${p.stock_minimo||5}</div>
         </div>
         <button class="btn btn-ghost btn-sm btn-green"
           onclick="modalStock('${p.codigo_barras}','${(p.nombre||'').replace(/'/g,"\\'")}')">📦+Stock</button>`;
      panel.appendChild(c);
    });
    m.appendChild(panel);
  } catch(e){ toast('Error al cargar stock bajo', false); }
}

// ── Cerrar modal con Escape ────────────────────────────────────
document.addEventListener('keydown', e => {
  if(e.key==='Escape'){
    cerrarModal();
    const detOv=document.querySelector('#det-overlay');
    if(detOv) detOv.classList.remove('open');
  }
});

// ── Arranque ──────────────────────────────────────────────────
(async function init(){
  await cargarProductos();
  renderTab();
  scheduleRefresh();
})();
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def root():
    return HTMLResponse(content=HTML_UI)


# ══════════════════════════════════════════════════════════════
#   PRODUCTOS
# ══════════════════════════════════════════════════════════════
@app.get("/producto/{codigo}")
def leer_producto(codigo: str):
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM productos WHERE codigo_barras = %s", (codigo,))
    prod = cur.fetchone()
    cur.close(); conn.close()
    if not prod:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return prod


@app.get("/productos/")
def listar_productos():
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM productos ORDER BY nombre ASC")
    productos = cur.fetchall()
    cur.close(); conn.close()
    return productos


def _crear_producto_logic(prod: Producto):
    conn = get_db()
    cur  = conn.cursor()
    try:
        cur.execute(
            """INSERT INTO productos
               (codigo_barras, nombre, precio_costo, precio_venta,
                stock, stock_minimo, categoria)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (prod.codigo_barras, prod.nombre, prod.precio_costo,
             prod.precio_venta,  prod.stock,  prod.stock_minimo, prod.categoria)
        )
        conn.commit()
        return {"mensaje": f"Producto '{prod.nombre}' creado correctamente"}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()


@app.post("/producto/", dependencies=AUTH)
def crear_producto_singular(prod: Producto):
    return _crear_producto_logic(prod)


@app.post("/productos/", dependencies=AUTH)
def crear_producto_plural(prod: Producto):
    return _crear_producto_logic(prod)


@app.put("/producto/{codigo}", dependencies=AUTH)
def actualizar_producto(codigo: str, item: ProductoUpdate):
    conn = get_db()
    cur  = conn.cursor()
    try:
        campos, valores = [], []
        if item.nombre       is not None: campos.append("nombre = %s");       valores.append(item.nombre)
        if item.precio_costo is not None: campos.append("precio_costo = %s"); valores.append(item.precio_costo)
        if item.precio_venta is not None: campos.append("precio_venta = %s"); valores.append(item.precio_venta)
        if item.stock        is not None: campos.append("stock = %s");        valores.append(item.stock)
        if item.stock_minimo is not None: campos.append("stock_minimo = %s"); valores.append(item.stock_minimo)
        if item.categoria    is not None: campos.append("categoria = %s");    valores.append(item.categoria)
        if not campos:
            return {"mensaje": "Nada que actualizar"}
        valores.append(codigo)
        cur.execute(
            f"UPDATE productos SET {', '.join(campos)} WHERE codigo_barras = %s",
            tuple(valores)
        )
        conn.commit()
        return {"mensaje": f"Producto {codigo} actualizado"}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()


@app.delete("/producto/{codigo}", dependencies=AUTH)
def eliminar_producto(codigo: str):
    conn = get_db()
    cur  = conn.cursor()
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


@app.patch("/producto/{codigo}/stock", dependencies=AUTH)
def agregar_stock(codigo: str, body: AgregarStock):
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cur.execute(
            """UPDATE productos SET stock = stock + %s
               WHERE codigo_barras = %s
               RETURNING stock, nombre""",
            (body.cantidad, codigo)
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Producto no encontrado")
        conn.commit()
        return {"mensaje": f"+{body.cantidad} unidades a '{row['nombre']}'",
                "stock_nuevo": row["stock"]}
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
@app.post("/vender/", dependencies=AUTH)
def procesar_venta(venta: Venta):
    conn    = get_db()
    cur     = conn.cursor(cursor_factory=RealDictCursor)
    errores = []
    try:
        precios: dict[str, int] = {}
        total_venta = 0
        for item in venta.items:
            cur.execute(
                "SELECT precio_venta, stock, nombre FROM productos WHERE codigo_barras = %s",
                (item.codigo_barras,)
            )
            prod = cur.fetchone()
            if not prod:
                errores.append(f"Producto {item.codigo_barras} no existe"); continue
            if prod["stock"] < item.cantidad:
                errores.append(
                    f"Stock insuficiente para '{prod['nombre']}' "
                    f"(disponible: {prod['stock']}, pedido: {item.cantidad})"
                ); continue
            precios[item.codigo_barras] = prod["precio_venta"]
            total_venta += prod["precio_venta"] * item.cantidad
        if errores:
            raise HTTPException(status_code=400, detail=", ".join(errores))
        for item in venta.items:
            cur.execute("UPDATE productos SET stock = stock - %s WHERE codigo_barras = %s",
                        (item.cantidad, item.codigo_barras))
        cur.execute(
            "INSERT INTO ventas (total, monto_recibido, vuelto) VALUES (%s, %s, %s) RETURNING id",
            (total_venta, venta.monto_recibido, venta.vuelto)
        )
        id_venta = cur.fetchone()["id"]
        for item in venta.items:
            precio = precios[item.codigo_barras]
            cur.execute(
                "INSERT INTO venta_detalle (id_venta, codigo_barras, cantidad, precio_unitario, subtotal) VALUES (%s, %s, %s, %s, %s)",
                (id_venta, item.codigo_barras, item.cantidad, precio, precio * item.cantidad)
            )
        conn.commit()
        return {"mensaje": "Venta exitosa", "id_venta": id_venta,
                "total": total_venta, "monto_recibido": venta.monto_recibido, "vuelto": venta.vuelto}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()


@app.get("/ventas/historial")
def historial_ventas(limite: int = 50):
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute(
        "SELECT id, total, monto_recibido, vuelto, fecha FROM ventas ORDER BY fecha DESC LIMIT %s",
        (limite,)
    )
    ventas = cur.fetchall()
    cur.close(); conn.close()
    return ventas


@app.get("/ventas/{id_venta}/detalle")
def detalle_venta(id_venta: int):
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT id, total, monto_recibido, vuelto, fecha FROM ventas WHERE id = %s", (id_venta,))
    venta = cur.fetchone()
    if not venta:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    cur.execute(
        """SELECT vd.codigo_barras, p.nombre, vd.cantidad, vd.precio_unitario, vd.subtotal
           FROM venta_detalle vd
           LEFT JOIN productos p ON p.codigo_barras = vd.codigo_barras
           WHERE vd.id_venta = %s""",
        (id_venta,)
    )
    items = cur.fetchall()
    cur.close(); conn.close()
    return {"venta": venta, "items": items}


@app.delete("/venta/{id_venta}", dependencies=AUTH)
def eliminar_venta(id_venta: int):
    conn = get_db()
    cur  = conn.cursor()
    try:
        cur.execute("SELECT id FROM ventas WHERE id = %s", (id_venta,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Venta no encontrada")
        cur.execute("DELETE FROM venta_detalle WHERE id_venta = %s", (id_venta,))
        cur.execute("DELETE FROM ventas WHERE id = %s", (id_venta,))
        conn.commit()
        return {"mensaje": f"Venta {id_venta} eliminada correctamente"}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cur.close(); conn.close()


# ══════════════════════════════════════════════════════════════
#   REPORTES
# ══════════════════════════════════════════════════════════════
@app.get("/reportes/ventas")
def reporte_ventas():
    TZ = "America/Santiago"
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute(f"""
        SELECT COALESCE(SUM(total),0) AS total, COUNT(*) AS n FROM ventas
        WHERE (fecha AT TIME ZONE '{TZ}')::date = (NOW() AT TIME ZONE '{TZ}')::date
    """)
    hoy = cur.fetchone()
    cur.execute(f"""
        SELECT COALESCE(SUM(total),0) AS total, COUNT(*) AS n FROM ventas
        WHERE date_trunc('month', fecha AT TIME ZONE '{TZ}')
            = date_trunc('month', NOW() AT TIME ZONE '{TZ}')
    """)
    mes = cur.fetchone()
    cur.execute(f"""
        SELECT COALESCE(SUM(total),0) AS total, COUNT(*) AS n FROM ventas
        WHERE date_trunc('week', fecha AT TIME ZONE '{TZ}')
            = date_trunc('week', NOW() AT TIME ZONE '{TZ}')
    """)
    semana = cur.fetchone()
    cur.execute(f"""
        SELECT (fecha AT TIME ZONE '{TZ}')::date AS dia,
               COALESCE(SUM(total),0) AS total, COUNT(*) AS n
        FROM ventas
        WHERE (fecha AT TIME ZONE '{TZ}')::date
              >= (NOW() AT TIME ZONE '{TZ}')::date - INTERVAL '6 days'
        GROUP BY dia ORDER BY dia ASC
    """)
    por_dia = cur.fetchall()
    cur.close(); conn.close()
    return {
        "ventas_hoy":    {"total": hoy["total"],    "transacciones": hoy["n"]},
        "ventas_semana": {"total": semana["total"],  "transacciones": semana["n"]},
        "ventas_mes":    {"total": mes["total"],     "transacciones": mes["n"]},
        "por_dia": [{"dia": str(r["dia"]), "total": r["total"], "n": r["n"]} for r in por_dia],
    }


@app.get("/reportes/stock-bajo")
def stock_bajo():
    conn = get_db()
    cur  = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""SELECT codigo_barras, nombre, stock, stock_minimo, categoria
                   FROM productos WHERE stock <= COALESCE(stock_minimo, 5) ORDER BY stock ASC""")
    prods = cur.fetchall()
    cur.close(); conn.close()
    return prods
