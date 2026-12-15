/* DailyBrief 共享 UI：列数控件、外观、data URI 图片解析、安全 DOM/卡片构建。ES5；无网络、无定时器。 */
(function(){"use strict";
var doc=document,root=doc.documentElement,media=null,mode="d",present=[],layout={},dataCache=null;
var KEYS={hot:{d:"dailybrief-cols-hot-desktop",m:"dailybrief-cols-hot-mobile"},follow:{d:"dailybrief-cols-follow-desktop",m:"dailybrief-cols-follow-mobile"},search:{d:"dailybrief-cols-search-desktop",m:"dailybrief-cols-search-mobile"}};
/* unit：桌面与手机下同一个控件的量纲不同（关注=每行几位 / 每行几条），标签跟着量纲走，按钮效果与标签永远一致 */
var GROUPS={
  hot:{label:"热榜",unit:{d:"条",m:"条"},attr:"data-hot-cols",d:[3,4,5,6],m:[1,2],dd:4,md:2},
  follow:{label:"关注",unit:{d:"位",m:"条"},attr:"data-follow-cols",d:[2,3,4,5,6],m:[1,2],dd:2,md:2},
  search:{label:"结果",unit:{d:"条",m:"条"},attr:"data-search-cols",d:[2,3,4,5,6],m:[1,2],dd:4,md:2}
};
var THEME_LABEL={auto:"外观：自动",light:"外观：浅色",dark:"外观：深色"};
var THEME_NAME={auto:"自动",light:"浅色",dark:"深色"};
var ASSET_RE=/^[A-Za-z0-9._-]+$/;
function each(list,fn){for(var i=0;i<list.length;i++){fn(list[i]);}}
function el(tag,cls,text){var n=doc.createElement(tag);if(cls){n.className=cls;}if(text!=null){n.textContent=String(text);}return n;}
function getStore(k){try{return window.localStorage.getItem(k)||"";}catch(e){return "";}}
function setStore(k,v){try{window.localStorage.setItem(k,String(v));}catch(e){}}
function modeNow(){if(window.matchMedia){media=media||window.matchMedia("(max-width: 640px)");if(media&&typeof media.matches==="boolean"){return media.matches?"m":"d";}}return (window.innerWidth||1024)<=640?"m":"d";}
function readCols(g,m){var raw=getStore(KEYS[g][m]),v=Number(raw),allowed=GROUPS[g][m];return raw!==""&&!isNaN(v)&&allowed.indexOf(v)>=0?v:(m==="m"?GROUPS[g].md:GROUPS[g].dd);}
function applyGroup(g,value){var cfg=GROUPS[g],allowed=cfg[mode];if(allowed.indexOf(value)<0){value=mode==="m"?cfg.md:cfg.dd;}layout[g]=value;root.setAttribute(cfg.attr,String(value));
var unit=cfg.unit[mode];
each(doc.querySelectorAll('[data-layout-group="'+g+'"]'),function(box){
var label=box.querySelector(".colswitch-label");if(label){label.textContent=cfg.label+" 每行";}
each(box.querySelectorAll(".col-btn"),function(btn){var cols=Number(btn.getAttribute("data-cols")),text=cfg.label+"每行 "+cols+" "+unit;btn.hidden=allowed.indexOf(cols)<0;btn.setAttribute("aria-label",text);btn.setAttribute("title",text);btn.setAttribute("aria-pressed",cols===value?"true":"false");});});}
function updateMax(){var max=0;each(present,function(g){if((layout[g]||0)>max){max=layout[g];}});if(max>0){root.setAttribute("data-layout-max",String(max));}else{root.removeAttribute("data-layout-max");}}
function refreshMode(force){var next=modeNow();if(!force&&next===mode){return;}mode=next;each(present,function(g){applyGroup(g,readCols(g,mode));});updateMax();}
function initLayout(){
for(var key in GROUPS){var cfg=GROUPS[key],boxes=doc.querySelectorAll('[data-layout-group="'+key+'"]'),all=[];
each(cfg.d.concat(cfg.m),function(v){if(all.indexOf(v)<0){all.push(v);}});all.sort(function(a,b){return a-b;});
each(boxes,function(box){var label=el("span","colswitch-label",cfg.label+" 每行");label.setAttribute("aria-hidden","true");box.appendChild(label);
each(all,function(cols){var btn=el("button","col-btn",cols);btn.type="button";btn.setAttribute("data-cols",String(cols));btn.setAttribute("aria-pressed","false");box.appendChild(btn);});});
if(boxes.length){present.push(key);}else{root.removeAttribute(GROUPS[key].attr);}}
if(!present.length){root.removeAttribute("data-layout-max");return;}
mode=modeNow();each(present,function(g){applyGroup(g,readCols(g,mode));});updateMax();
each(doc.querySelectorAll(".colswitch"),function(box){var g=box.getAttribute("data-layout-group");box.addEventListener("click",function(ev){var btn=ev.target;while(btn&&btn!==box&&!(btn.getAttribute&&btn.getAttribute("data-cols"))){btn=btn.parentNode;}if(!btn||btn===box||!GROUPS[g]||present.indexOf(g)<0){return;}refreshMode(false);var value=Number(btn.getAttribute("data-cols"));if(GROUPS[g][mode].indexOf(value)<0){return;}layout[g]=value;setStore(KEYS[g][mode],value);applyGroup(g,value);updateMax();},false);});
if(window.matchMedia){media=media||window.matchMedia("(max-width: 640px)");if(media){if(media.addEventListener){media.addEventListener("change",function(){refreshMode(false);},false);}else if(media.addListener){media.addListener(function(){refreshMode(false);});}}}
window.addEventListener("resize",function(){refreshMode(false);},false);}
function themeNow(){var saved=getStore("dailybrief-theme");return saved==="light"||saved==="dark"?saved:"auto";}
function applyTheme(value){root.setAttribute("data-theme",value);var btn=doc.getElementById("theme-toggle");if(btn){btn.textContent=THEME_LABEL[value]||THEME_LABEL.auto;btn.setAttribute("title","切换外观（当前："+(THEME_NAME[value]||"自动")+"）");}}
function initTheme(){applyTheme(themeNow());var btn=doc.getElementById("theme-toggle");if(!btn){return;}
btn.onclick=function(){var now=themeNow(),next=now==="auto"?"light":(now==="light"?"dark":"auto");setStore("dailybrief-theme",next);applyTheme(next);};}
function prefersReducedMotion(){return !!(window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches);}
function setClass(node,name,on){if(on){node.classList.add(name);}else{node.classList.remove(name);}}
function focusWithoutScroll(node){if(node&&node.focus){try{node.focus({preventScroll:true});}catch(e){}}}
function readData(){if(dataCache){return dataCache;}var node=doc.getElementById("dailybrief-data");dataCache={};if(node){try{dataCache=JSON.parse(node.textContent||"{}")||{};}catch(e){dataCache={};}}return dataCache;}
function safeExternalUrl(v){var t=String(v||"").replace(/^\s+|\s+$/g,"");return /^https?:\/\/[^\s\/@]+/i.test(t)&&!/[\u0000-\u001f\u007f]/.test(t)?t:"";}
function safeJumpUrl(v){var t=String(v||"").replace(/^\s+|\s+$/g,"");return /^[^\/.][^\/\\]*\.html$/.test(t)?t:"";}
function resolveAsset(name){var key=String(name||"");if(!ASSET_RE.test(key)){return "";}
var imgs=doc.querySelectorAll('img[data-asset="'+key+'"]');
for(var i=0;i<imgs.length;i++){var src=imgs[i].getAttribute("src");if(src){return src;}}
var assets=readData().assets;return assets&&typeof assets[key]==="string"?assets[key]:"";}
/* 同一张图只内联一次：重复出现的 <img> 只有 data-asset，这里按名字补上 src */
function hydrateImages(){var imgs=doc.querySelectorAll("img[data-asset]:not([src])");
for(var i=0;i<imgs.length;i++){(function(img){var src=resolveAsset(img.getAttribute("data-asset"));if(!src){return;}
img.addEventListener("load",function(){var box=img.parentNode;if(box&&box.className==="thumb is-empty"){box.className="thumb";}},false);
img.src=src;})(imgs[i]);}}
/* 图片解码失败：容器保留 16:9 占位，卡片高度与同排保持一致 */
function failImage(img){var box=img.parentNode;if(img.parentNode){img.parentNode.removeChild(img);}if(box&&box.className==="thumb"){box.className="thumb is-empty";}}
function highlightText(text,needle){var frag=doc.createDocumentFragment(),value=String(text||""),pos=0;if(!needle){frag.appendChild(doc.createTextNode(value));return frag;}var lower=value.toLowerCase(),idx=lower.indexOf(needle);
while(idx>=0){if(idx>pos){frag.appendChild(doc.createTextNode(value.slice(pos,idx)));}frag.appendChild(el("mark","hl",value.slice(idx,idx+needle.length)));pos=idx+needle.length;idx=lower.indexOf(needle,pos);}
if(pos<value.length){frag.appendChild(doc.createTextNode(value.slice(pos)));}return frag;}
function thumbNode(cover){var thumb=el("div","thumb");if(cover){var img=doc.createElement("img");img.src=cover;img.alt="";img.decoding="async";img.addEventListener("error",function(){failImage(img);},false);thumb.appendChild(img);}else{thumb.className="thumb is-empty";}return thumb;}
function cardNode(model,opts){opts=opts||{};var needle=opts.needle||"",article=el("article","card"+(opts.className?" "+opts.className:""));if(model.id){article.setAttribute("data-id",String(model.id));}
var cover=resolveAsset(model.cover);
if(cover||opts.placeholder){article.appendChild(thumbNode(cover));}
var body=el("div","body"),title=el("h4"),content=needle?highlightText(model.title,needle):doc.createTextNode(String(model.title||""));var url=safeExternalUrl(model.url);
if(url){var link=el("a");link.href=url;link.target="_blank";link.rel="noopener noreferrer";link.appendChild(content);title.appendChild(link);}else{title.appendChild(content);}body.appendChild(title);
if(model.summary){var p=el("p");p.appendChild(needle?highlightText(model.summary,needle):doc.createTextNode(String(model.summary)));body.appendChild(p);}
var meta=el("div","meta");if(model.isNew){meta.appendChild(el("span","badge-new","NEW"));}meta.appendChild(el("span","src",model.sourceLabel||"来源"));if(model.author){meta.appendChild(el("span","",model.author));}if(model.time){meta.appendChild(el("time","",model.time));}
each(model.zones||[],function(zone){meta.appendChild(el("span","ptag",zone));});body.appendChild(meta);
var jump=safeJumpUrl(model.jump);if(jump){var jumpLink=el("a","jumplink","打开当天简报 →");jumpLink.href=jump;body.appendChild(jumpLink);}
article.appendChild(body);return article;}
window.DailyBriefUI={cardNode:cardNode,resolveAsset:resolveAsset,readData:readData,safeExternalUrl:safeExternalUrl,safeJumpUrl:safeJumpUrl,el:el,setClass:setClass,focusWithoutScroll:focusWithoutScroll,prefersReducedMotion:prefersReducedMotion,failImage:failImage};
function initShared(){initTheme();initLayout();hydrateImages();}
if(doc.readyState==="loading"){doc.addEventListener("DOMContentLoaded",initShared,false);}else{initShared();}
})();
