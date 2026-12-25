import {readFileSync} from 'node:fs';
const dictionary=JSON.parse(readFileSync(new URL('./dictionary.json',import.meta.url),'utf8'));
function createSeedCodec(dictionary) {
  const catalog=new Map(dictionary.map(d=>[d.key,d]));
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  const text=s=>typeof s==='string' && s.length>0 && s.length<=160;
  const count=n=>Number.isSafeInteger(n)&&n>=0;
  const scopes='ALL OTHER QB RB WR TE K LB DB DL CB DT DE S D/ST FLEX UNSPECIFIED'.split(' ');
  const limit=1024*1024;
  function normalize(x){
    check(x?.source==='ESPN'&&x.sport==='NFL'&&x.dictionaryVersion==='0.2.1','来源或字典版本不支持');
    const snapshot=x.format==='JFFL-Scoring'&&x.schemaVersion===1;
    check(snapshot||(x.format==='JFFL-Seed'&&x.version===1),'格式或版本不支持');
    check(x.coverage==='partial'&&count(x.hidden)&&count(x.folds),'缺少覆盖范围');
    check(Array.isArray(x.rules)&&x.rules.length>0&&x.rules.length<=3000,'规则数量异常');
    check(Array.isArray(x.modes)&&x.modes.length<=100,'位置模式异常');
    const modes=x.modes.map(({group,value})=>{
      check(text(group)&&text(value),'无效位置设置');return {group,value};
    });
    const seen=new Set();
    const rules=x.rules.map((r,i)=>{
      const {key,scope,enabled,points,unit,per,condition,options}=r;
      const d=catalog.get(key),id=key+'@'+scope;
      check(d&&r.group===d.group&&r.code===d.code&&r.subject===key.split('.')[0],'第 '+(i+1)+' 行未映射或分类异常');
      check(scopes.includes(scope)&&!seen.has(id),id+' 位置不明或重复');seen.add(id);
      check(typeof enabled==='boolean'&&Number.isFinite(points),id+' 状态或分值不明');
      check(unit===d.unit&&Number.isFinite(per)&&per>0,id+' 单位异常');
      check(Array.isArray(options)&&options.length<=32&&options.every(text),id+' 选项异常');
      const nums=options.filter(s=>Number.isFinite(Number(s)));
      check(nums.length<=1&&(!nums.length||Number(nums[0])===per),id+' 计量冲突');
      const c=d.condition;
      check(c===null?condition===null:condition&&Object.keys(condition).length===4&&Object.keys(c).every(k=>condition[k]===c[k]),id+' 触发条件与字典不符');
      return {key,group:d.group,code:d.code,subject:r.subject,scope,enabled,points,unit,per,condition:c?{...c}:null,options:[...options]};
    });
    let meta;
    if(x.meta!==undefined){
      check(x.meta&&typeof x.meta.name==='string'&&x.meta.name.length<=60&&typeof x.meta.description==='string'&&x.meta.description.length<=180,'名称或说明无效');
      meta={name:x.meta.name,description:x.meta.description};
    }
    return {...(meta?{meta}:{}),format:'JFFL-Seed',version:1,dictionaryVersion:'0.2.1',source:'ESPN',sport:'NFL',coverage:'partial',hidden:x.hidden,folds:x.folds,modes,rules};
  }
  function crc(a){
    let n=-1;
    for(const b of a){n^=b;for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0);}
    return ((~n)>>>0).toString(16).padStart(8,'0');
  }
  async function transform(bytes,stream){
    const reader=new Blob([bytes]).stream().pipeThrough(stream).getReader();
    const chunks=[];let size=0;
    while(true){
      const {done,value}=await reader.read();if(done)break;
      size+=value.length;
      if(size>limit){await reader.cancel();throw Error('内容超过 1 MiB');}
      chunks.push(value);
    }
    return new Uint8Array(await new Blob(chunks).arrayBuffer());
  }
  function base64(a){
    let s='';for(let i=0;i<a.length;i+=8192)s+=String.fromCharCode(...a.subarray(i,i+8192));
    return btoa(s).split('+').join('-').split('/').join('_').replace(/=+$/,'');
  }
  async function encode(x){
    const raw=new TextEncoder().encode(JSON.stringify(normalize(x)));
    check(raw.length<=limit,'种子过大');
    const bytes=await transform(raw,new CompressionStream('gzip'));
    return 'JFFL1.'+base64(bytes)+'.'+crc(bytes);
  }
  async function decode(s){
    check(typeof s==='string'&&s.length<1500000,'无效种子长度');
    const parts=s.trim().split('.');
    check(parts.length===3&&parts[0]==='JFFL1'&&/^[a-zA-Z0-9_-]+$/.test(parts[1]),'种子格式或版本错误');
    const bytes=Uint8Array.from(atob(parts[1].split('-').join('+').split('_').join('/')),v=>v.charCodeAt(0));
    check(bytes.length<=limit&&crc(bytes)===parts[2]&&base64(bytes)===parts[1],'校验失败，请重新复制');
    const raw=await transform(bytes,new DecompressionStream('gzip'));
    const x=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
    check(x.format==='JFFL-Seed','无效载荷');
    return normalize(x);
  }
  return {normalize,encode,decode};
}
function createImporter(codec,dictionary){
  const groups=new Set(dictionary.map(d=>d.group));
  function validate(seed){
    const modes=new Map(), scopes=new Map();
    for(const m of seed.modes){
      if(!groups.has(m.group)||modes.has(m.group))throw Error('位置模式重复或分类未知');
      modes.set(m.group,m.value);
    }
    for(const r of seed.rules){
      const set=scopes.get(r.key)||new Set();
      set.add(r.scope);scopes.set(r.key,set);
      if((set.size>1&&(set.has('ALL')||set.has('UNSPECIFIED')))||
        (/same for all positions/i.test(modes.get(r.group)||'')&&r.scope!=='ALL'))
        throw Error(r.key+' 的位置与分组模式冲突');
    }
    return seed;
  }
  async function parse(input,kind){
    if(typeof input!=='string'||input.length>1500000)throw Error('内容过长');
    const s=input.trim();
    if(!s)throw Error('请输入种子或选择文件');
    try{
      if(kind==='json'){
        let obj;
        try{obj=JSON.parse(s);}catch{throw Error('JSON 格式错误，请使用完整的种子文件');}
        if(obj?.format!=='JFFL-Seed'||obj.version!==1)throw Error('仅支持 JFFL-Seed V1，请勿导入检查快照');
        return validate(codec.normalize(obj));
      }
      return validate(await codec.decode(s));
    }catch(e){
      throw Error(/[\u4e00-\u9fff]/.test(e.message)?e.message:'内容损坏或字段类型不正确，请重新导出');
    }
  }
  async function readFile(file){
    if(!file||!/[.](txt|json)$/i.test(file.name))throw Error('请选择 TXT 或 JSON 文件');
    if(file.size>1500000)throw Error('文件过大，最大 1.5 MB');
    let text;
    try{text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());}
    catch{throw Error('文件无法读取，请使用 UTF-8 编码');}
    return parse(text,/\.json$/i.test(file.name)?'json':'txt');
  }
  return {parse,readFile};
}
const importer=createImporter(createSeedCodec(dictionary),dictionary);
if(!process.argv[2])throw Error('node validate.mjs file.seed.json');
for(const path of process.argv.slice(2)){
 const bytes=readFileSync(path);
 const seed=await importer.readFile({name:path,size:bytes.length,arrayBuffer:async()=>bytes});
 console.log('PASS',path,seed.meta?.name,seed.rules.length,'rows',seed.rules.filter(r=>r.enabled).length,'enabled');
}
