"""Make build/demo/window-demo.html: the program's real page with a made-up program behind it. Opens in any browser, uses no
microphone, plays nothing and changes nothing.   python tools/make_demo.py"""
import base64
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
from config import VERSION  # noqa: E402
from texts import LANG_NAMES, RTL_LANGS, TEXTS  # noqa: E402

FAKE = """
{const st={on:true,lang:'he',theme:'dark',filter:50,mic:'',mics:[['a','USB Microphone'],['b','Headset']],name:'USB Microphone',vol:73,vol_default:90,mon:false,
 auto:true,ver:VER,prob:'',fixing:false,manual:false,pick:false,rate:48000,rec:'',has_rec:false,upd:'',upd_err:'',offer:null,note:null,adj:null,adjusted:false};
let rev=1,n=0,t0=performance.now(),hear,timer,way,at=0;const put=o=>{Object.assign(st,o);rev++},R=Math.random,step=()=>st.adj?st.adj.step:'';
// the automatic adjustment, as if a weak voice came
const adj=(step,o)=>{at=performance.now();put({adj:{step,hint:'',why:'',tip:'',voices:'',vol:[st.vol,st.vol],filter:[st.filter,st.filter],...o}})};
const part=()=>{const t=performance.now()-at,x=step()==='quiet'?(t-600)/3000:step()==='talk'?(t-1000)/5000:0;return Math.max(0,Math.min(1,x))};
const one=()=>{const i=n++,word=step()!=='quiet'&&i%190<130&&i%17<14,v=word?(.03+.13*Math.abs(Math.sin(i/9)))*(.7+R()*.4):.00005,z=.004*(.6+R()*.8)+(i%97<14?.03*R():0);return[Math.hypot(v,z),v]};
const later=(ms,o)=>{clearTimeout(timer);timer=setTimeout(()=>put(o),ms)};
const does={boot:()=>({texts:TEXTS_,langs:LANGS_,rtl:RTL_,rev,state:{...st}}),
 poll:r=>{const k=Math.min(60,Math.floor((performance.now()-t0)/20)-n),cols=[];for(let i=0;i<k;i++)cols.push(one());if(performance.now()-t0-n*20>1500)t0=performance.now()-n*20;return{live:true,cols,rev,state:r===rev?null:{...st},part:part()}},
 set_on:v=>put({on:v}),set_lang:v=>put({lang:v}),set_theme:v=>put({theme:v}),set_filter:v=>put({filter:v}),set_mic:v=>put({mic:v}),set_volume:v=>put({vol:v}),
 reset_volume:()=>put({vol:90}),set_autostart:v=>put({auto:v}),set_monitor:v=>put({mon:v}),check_update:()=>{put({upd:'chk'});setTimeout(()=>put({upd:'upd_none'}),1200)},
 adjust:w=>{clearTimeout(way);const a=st.adj;if(w!=='start')return put({adj:null,...(w==='undo'?{vol:a.vol[0],filter:a.filter[0],adjusted:false}:{})});
  adj('quiet');way=setTimeout(()=>{adj('talk');way=setTimeout(()=>{const vol=[st.vol,88],filter=[st.filter,50];put({vol:88,filter:50,adjusted:true});adj('done',{vol,filter})},6000)},3600)},
 fix:()=>{put({fixing:true});setTimeout(()=>put({fixing:false,prob:'',note:{id:rev,key:'fix_done',args:{}}}),1500)},
 record:()=>{put({rec:'rec'});does.at=performance.now()},stop:()=>{if(st.rec==='rec'){does.len=performance.now()-does.at;does.replay()}else put({rec:''})},
 replay:()=>{put({rec:'play',has_rec:true});later(does.len,{rec:''})}};
window.chrome=window.chrome||{};
Object.defineProperty(window.chrome,'webview',{value:{addEventListener:(_,f)=>hear=f,postMessage:([id,name,...a])=>{let r=null;if(typeof does[name]==='function')r=does[name](...a)??null;setTimeout(()=>hear({data:[id,r]}),0)}}});}
"""


def main():
    web = os.path.join(ROOT, "src", "web")
    with open(os.path.join(web, "index.html"), encoding="utf-8") as f:
        page = f.read()
    page = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', "", page)

    def picture(m):
        with open(os.path.join(web, "media", m.group(1)), "rb") as f:
            return 'src="data:image/webp;base64,' + base64.b64encode(f.read()).decode() + '"'
    page = re.sub(r'src="media/([^"]+)"', picture, page)
    dump = lambda x: json.dumps(x, ensure_ascii=False).replace("</", "<\\/")  # noqa: E731
    fake = FAKE.replace("VER,", dump(VERSION) + ",").replace("TEXTS_", dump(TEXTS)).replace("LANGS_", dump(LANG_NAMES)).replace("RTL_", dump(list(RTL_LANGS)))
    page = page.replace("<script>", "<script>" + fake + "</script>\n<script>", 1)
    # in a browser the window keeps its shape, in the middle
    page = page.replace("</style>", "html,body{background:#20242b}.win{box-shadow:0 0 0 1px #1d3b69}\n</style>", 1)
    page = page.replace("win.style.transform=z===1?'':`scale(${z})`;",
                        "z=Math.min(1.5,z);zoom=z;win.style.transform=`translate(${(innerWidth-800*z)/2}px,${(innerHeight-560*z)/2}px) scale(${z})`;")
    out = os.path.join(ROOT, "build", "demo", "window-demo.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    print(os.path.abspath(out))


if __name__ == "__main__":
    main()
