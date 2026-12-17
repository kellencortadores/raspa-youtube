"""Busca de termos nos títulos dos vídeos dos seus canais, por categoria.
O HTML vai crescendo: categoria > termo > canal > vídeos, com botão de baixar.
Instalar uma vez:  py -m pip install -U yt-dlp
(Opcional, para baixar em qualidade máxima: instalar o ffmpeg e deixar no PATH)
"""
import html, json, shutil, threading, unicodedata, webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import tkinter as tk
from tkinter import ttk, messagebox

PASTA = Path(__file__).resolve().parent
ARQ_CANAIS = PASTA / "canais.json"            # categoria -> lista de canais
ARQ_CACHE = PASTA / "videos_salvos.json"      # canal -> todos os vídeos (id, título)
ARQ_BUSCAS = PASTA / "buscas.json"            # categoria -> termo -> resultado
ARQ_BAIXADOS = PASTA / "baixados.json"        # id do vídeo -> pasta onde foi salvo
ARQ_HTML = PASTA / "resultado_busca.html"
PASTA_DOWNLOADS = PASTA / "Downloads_YouTube"  # cada categoria ganha uma subpasta

TRAVA = threading.Lock()
ESTADO = {}      # id -> "baixando" / "erro"
PORTA = 8765


def carregar(arq, padrao):
    if not arq.exists():
        return padrao
    return json.loads(arq.read_text(encoding="utf-8"))


def salvar(arq, dados):
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")


BUSCAS = carregar(ARQ_BUSCAS, {})
BAIXADOS = carregar(ARQ_BAIXADOS, {})


def simples(texto):
    """minúsculas e sem acentos: 'Suavização' -> 'suavizacao'"""
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def nome_de_pasta(texto):
    return "".join(c for c in texto if c not in '\\/:*?"<>|').strip() or "Geral"


def url_videos(url):
    url = url.strip().split("?")[0].rstrip("/")
    for fim in ("/videos", "/featured", "/shorts", "/streams", "/playlists"):
        url = url.removesuffix(fim)
    return url + "/videos"


def baixar_lista(url):
    import yt_dlp
    opcoes = {"extract_flat": True, "quiet": True, "skip_download": True,
              "extractor_args": {"youtube": {"lang": ["pt"]}}}
    with yt_dlp.YoutubeDL(opcoes) as y:
        info = y.extract_info(url, download=False)
    return {
        "nome": info.get("channel") or info.get("title") or url,
        "videos": [{"id": v["id"], "titulo": v.get("title") or ""}
                   for v in info.get("entries", []) if v.get("id")],
    }


def filtrar(videos, termos):
    chaves = [simples(t.strip()) for t in termos.split(",") if t.strip()]
    return [v for v in videos if any(c in simples(v["titulo"]) for c in chaves)]


# ---------- download ----------

def estado(id_video):
    if id_video in BAIXADOS:
        return "ok"
    return ESTADO.get(id_video, "")


def iniciar_download(id_video, categoria):
    if ESTADO.get(id_video) == "baixando" or id_video in BAIXADOS:
        return
    ESTADO[id_video] = "baixando"
    threading.Thread(target=baixar_video, args=(id_video, categoria), daemon=True).start()


def baixar_video(id_video, categoria):
    try:
        import yt_dlp
        pasta = PASTA_DOWNLOADS / nome_de_pasta(categoria)
        pasta.mkdir(parents=True, exist_ok=True)
        opcoes = {"outtmpl": str(pasta / "%(title)s [%(id)s].%(ext)s"),
                  "quiet": True, "noplaylist": True, "no_color": True,
                  "remote_components": ["ejs:github"]}
        if shutil.which("ffmpeg"):
            opcoes.update({"format": "bv*+ba/b", "merge_output_format": "mp4"})
        else:
            opcoes["format"] = "b/best"   # sem ffmpeg: arquivo único (até 720p)
        with yt_dlp.YoutubeDL(opcoes) as y:
            y.download(["https://www.youtube.com/watch?v=" + id_video])
        with TRAVA:
            BAIXADOS[id_video] = str(pasta)
            salvar(ARQ_BAIXADOS, BAIXADOS)
        gerar_html()
        ESTADO.pop(id_video, None)
    except Exception as erro:
        print("Erro ao baixar", id_video, "->", erro)
        dica = ""
        if "format is not available" in str(erro) and not shutil.which("deno"):
            dica = ("\n\nProvável causa: falta o Deno (o yt-dlp precisa dele para o YouTube).\n"
                    "No PowerShell: winget install DenoLand.Deno\n"
                    "Depois feche e abra este programa de novo.")
        ESTADO[id_video] = "erro|" + str(erro)[:300] + dica


# ---------- HTML ----------

MODELO = r"""<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Meus achados no YouTube</title><style>
:root{color-scheme:light dark;--fundo:#eef1f4;--caixa:#fff;--texto:#1d2733;--cor:#c4540a}
@media(prefers-color-scheme:dark){:root{--fundo:#1b222b;--caixa:#26303b;--texto:#e8edf2;--cor:#ff9a4d}}
body{font:16px/1.4 "Segoe UI",sans-serif;background:var(--fundo);color:var(--texto);max-width:900px;margin:auto;padding:20px}
h1{margin:0} small{opacity:.7;font-weight:normal}
details.c>summary{font-size:1.5em;font-weight:bold;color:var(--cor);margin:26px 0 6px;cursor:pointer}
details.t{margin:10px 0 10px 14px}
details.t>summary{font-size:1.15em;font-weight:bold;cursor:pointer}
h4{margin:14px 0 4px}
input{width:100%;box-sizing:border-box;font:inherit;padding:10px;margin-top:14px}
.v{display:flex;gap:14px;align-items:center;background:var(--caixa);padding:8px;margin:6px 0;border-radius:8px}
.v a{display:flex;gap:14px;align-items:center;flex:1;color:inherit;text-decoration:none}
.v a:hover,.v a:focus{outline:2px solid var(--cor)} .v a:visited{opacity:.55}
img{width:160px;max-width:35%;border-radius:4px}
button{font:inherit;cursor:pointer;padding:6px 10px;border-radius:6px;border:1px solid var(--cor);background:none;color:var(--cor)}
button:disabled{opacity:.6;cursor:default}
.x{font-size:.8em;margin:4px 0}
</style>
<h1>Meus achados no YouTube</h1><div>Atualizado em __DATA__</div>
<input placeholder="Filtrar nesta página" oninput="filtro(this.value)">
__CORPO__
<script>
const s=t=>t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
function filtro(q){document.querySelectorAll('.v').forEach(a=>a.style.display=s(a.textContent).includes(s(q))?'':'none')}
async function baixar(b){
  b.disabled=true;b.textContent='Baixando...';
  try{
    await fetch('/baixar?id='+b.dataset.id+'&cat='+encodeURIComponent(b.dataset.cat));
    const t=setInterval(async()=>{
      const r=await (await fetch('/estado?id='+b.dataset.id)).text();
      if(r=='ok'){b.textContent='✔ Baixado';clearInterval(t)}
      else if(r.startsWith('erro')){b.textContent='Erro - tentar de novo';b.disabled=false;clearInterval(t);alert(r.slice(5))}
    },2000);
  }catch(e){b.textContent='Abra pelo programa';b.disabled=false}
}
async function remover(b){
  if(!confirm('Remover esta busca da página?'))return;
  await fetch('/remover?cat='+encodeURIComponent(b.dataset.cat)+'&termo='+encodeURIComponent(b.dataset.termo));
  location.reload();
}
</script></html>"""


def cartao(v, categoria):
    e = html.escape
    pronto = v["id"] in BAIXADOS
    botao = (f'<button data-id="{e(v["id"])}" data-cat="{e(categoria)}" onclick="baixar(this)"'
             f'{" disabled" if pronto else ""}>{"✔ Baixado" if pronto else "⬇ Baixar"}</button>')
    return (f'<div class="v"><a target="_blank" href="https://www.youtube.com/watch?v={e(v["id"])}">'
            f'<img loading="lazy" alt="" src="https://i.ytimg.com/vi/{e(v["id"])}/mqdefault.jpg">'
            f'<span>{e(v["titulo"])}</span></a>{botao}</div>')


def gerar_html():
    e = html.escape
    corpo = ""
    for cat, termos in BUSCAS.items():
        blocos = ""
        for termo, b in termos.items():
            total = sum(len(g["videos"]) for g in b["grupos"])
            canais = "".join(
                f'<h4>{e(g["canal"])} <small>{len(g["videos"])}</small></h4>'
                + "".join(cartao(v, cat) for v in g["videos"])
                for g in b["grupos"])
            if not total:
                canais = "<p>Nenhum título com esse termo. Tente sinônimos separados por vírgula.</p>"
            blocos += (f'<details open class="t"><summary>{e(termo)} '
                       f'<small>{total} vídeo(s) · {e(b["data"])}</small></summary>'
                       f'<button class="x" data-cat="{e(cat)}" data-termo="{e(termo)}" '
                       f'onclick="remover(this)">remover esta busca</button>{canais}</details>')
        corpo += f'<details open class="c"><summary>{e(cat)}</summary>{blocos}</details>'
    if not corpo:
        corpo = "<p>Ainda nenhuma busca feita.</p>"
    pagina = (MODELO.replace("__CORPO__", corpo)
                    .replace("__DATA__", f"{datetime.now():%d/%m/%Y %H:%M}"))
    ARQ_HTML.write_text(pagina, encoding="utf-8")


def remover_busca(cat, termo):
    with TRAVA:
        BUSCAS.get(cat, {}).pop(termo, None)
        if cat in BUSCAS and not BUSCAS[cat]:
            del BUSCAS[cat]
        salvar(ARQ_BUSCAS, BUSCAS)
    gerar_html()


# ---------- servidor local (faz os botões do HTML funcionarem) ----------

class Pedido(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def responder(self, corpo, tipo="text/plain; charset=utf-8"):
        dados = corpo.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            self.responder(ARQ_HTML.read_text(encoding="utf-8"), "text/html; charset=utf-8")
        elif u.path == "/baixar":
            iniciar_download(q.get("id", ""), q.get("cat", "Geral"))
            self.responder("ok")
        elif u.path == "/estado":
            self.responder(estado(q.get("id", "")))
        elif u.path == "/remover":
            remover_busca(q.get("cat", ""), q.get("termo", ""))
            self.responder("ok")
        else:
            self.send_error(404)


def iniciar_servidor():
    global PORTA
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORTA), Pedido)
    except OSError:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Pedido)
        PORTA = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()


# ---------- janela ----------

class App:
    def __init__(self, raiz):
        self.raiz = raiz
        self.dados = carregar(ARQ_CANAIS, {"Blender": ["https://www.youtube.com/@DanielFranco3d/videos"]})
        raiz.title("Busca nos meus canais")
        q = ttk.Frame(raiz, padding=14)
        q.pack(fill="both", expand=True)
        q.columnconfigure(0, weight=1)
        q.rowconfigure(3, weight=1)

        ttk.Label(q, text="Categoria (escolha, ou digite uma nova)").grid(sticky="w")
        self.cat = ttk.Combobox(q, values=list(self.dados))
        self.cat.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.cat.set(next(iter(self.dados), ""))
        self.cat.bind("<<ComboboxSelected>>", lambda _: self.mostrar())
        self.cat.bind("<KeyRelease>", lambda _: self.mostrar())

        ttk.Label(q, text="Canais desta categoria").grid(row=2, sticky="w", pady=(10, 0))
        self.lista = tk.Listbox(q, height=8, width=70)
        self.lista.grid(row=3, column=0, columnspan=2, sticky="nsew")
        self.novo = ttk.Entry(q)
        self.novo.grid(row=4, column=0, sticky="ew", pady=4)
        ttk.Button(q, text="Adicionar canal", command=self.adicionar).grid(row=4, column=1, sticky="ew")
        ttk.Button(q, text="Remover selecionado", command=self.remover).grid(row=5, column=1, sticky="ew")

        ttk.Label(q, text="Termo (sinônimos separados por vírgula)").grid(row=6, sticky="w", pady=(10, 0))
        self.termo = ttk.Entry(q)
        self.termo.grid(row=7, column=0, sticky="ew")
        self.termo.bind("<Return>", lambda _: self.buscar())
        self.botao = ttk.Button(q, text="Buscar e gerar HTML", command=self.buscar)
        self.botao.grid(row=7, column=1, sticky="ew")
        self.atualizar = tk.BooleanVar()
        ttk.Checkbutton(q, text="Procurar vídeos novos nos canais", variable=self.atualizar).grid(row=8, sticky="w")
        ttk.Button(q, text="Abrir página", command=self.abrir).grid(row=8, column=1, sticky="ew")
        self.status = ttk.Label(q, text="Deixe esta janela aberta para os botões de baixar funcionarem.")
        self.status.grid(row=9, columnspan=2, sticky="w", pady=(8, 0))
        self.mostrar()

    def abrir(self):
        webbrowser.open(f"http://127.0.0.1:{PORTA}/")

    def mostrar(self):
        self.lista.delete(0, "end")
        for url in self.dados.get(self.cat.get().strip(), []):
            self.lista.insert("end", url)

    def adicionar(self):
        cat, url = self.cat.get().strip(), self.novo.get().strip()
        if not cat or "youtube.com/" not in url:
            messagebox.showwarning("Falta algo", "Informe a categoria e cole o endereço do canal no YouTube.")
            return
        url = url_videos(url)
        if url not in self.dados.setdefault(cat, []):
            self.dados[cat].append(url)
        salvar(ARQ_CANAIS, self.dados)
        self.cat["values"] = list(self.dados)
        self.novo.delete(0, "end")
        self.mostrar()

    def remover(self):
        sel = self.lista.curselection()
        if sel:
            del self.dados[self.cat.get().strip()][sel[0]]
            salvar(ARQ_CANAIS, self.dados)
            self.mostrar()

    def buscar(self):
        cat, termos = self.cat.get().strip(), self.termo.get().strip()
        canais = list(self.dados.get(cat, []))
        if str(self.botao["state"]) == "disabled":
            return
        if not canais or not termos.replace(",", "").strip():
            messagebox.showwarning("Falta algo", "Escolha uma categoria com canais e digite o termo.")
            return
        self.botao["state"] = "disabled"
        threading.Thread(target=self.trabalhar, daemon=True,
                         args=(cat, termos, canais, self.atualizar.get())).start()

    def avisar(self, texto):
        self.raiz.after(0, lambda: self.status.config(text=texto))

    def trabalhar(self, cat, termos, canais, atualizar):
        grupos, avisos = [], []
        try:
            cache = carregar(ARQ_CACHE, {})
            for i, url in enumerate(canais, 1):
                self.avisar(f"Lendo canal {i} de {len(canais)}...")
                if atualizar or url not in cache:
                    try:
                        cache[url] = baixar_lista(url)
                        salvar(ARQ_CACHE, cache)
                    except ImportError:
                        raise RuntimeError("Falta instalar: py -m pip install -U yt-dlp")
                    except Exception as erro:
                        avisos.append(f"Não consegui atualizar {url}: {erro}")
                if url in cache:
                    achados = filtrar(cache[url]["videos"], termos)
                    if achados:
                        grupos.append({"canal": cache[url]["nome"], "videos": achados})
            with TRAVA:
                BUSCAS.setdefault(cat, {})[termos] = {
                    "data": f"{datetime.now():%d/%m/%Y %H:%M}", "grupos": grupos}
                salvar(ARQ_BUSCAS, BUSCAS)
            gerar_html()
            self.raiz.after(0, self.abrir)
            total = sum(len(g["videos"]) for g in grupos)
            self.avisar(f"Pronto: {total} vídeo(s). {len(avisos)} canal(is) com erro.")
        except Exception as erro:
            self.avisar(str(erro))
        finally:
            self.raiz.after(0, lambda: self.botao.config(state="normal"))


if __name__ == "__main__":
    gerar_html()
    iniciar_servidor()
    janela = tk.Tk()
    App(janela)
    janela.mainloop()
