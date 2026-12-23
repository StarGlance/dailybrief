/* DailyBrief 全库搜索页：读取内联 JSON 索引，实时过滤并高亮。ES5；无网络、无定时器。 */
(function(){"use strict";
var doc=document,UI=window.DailyBriefUI,data=UI.readData(),items=Array.isArray(data.items)?data.items:[],results=doc.getElementById("results"),empty=doc.getElementById("empty"),input=doc.getElementById("q"),counter=doc.getElementById("q-count"),lastCols=0;
function blobOf(row){return [row.t,row.s,row.a,row.src_label,row.d,(row.z||[]).join(" ")].join(" ").toLowerCase();}
function colsNow(){var n=Number(doc.documentElement.getAttribute("data-search-cols"));return n>0?n:1;}
/* 同一排里只要有一张有封面，其余补等高占位：每排都整齐，不会出现一图一文；整排都没封面就整排文字卡 */
function collect(needle){var rows=[],cols=colsNow(),i,k,any;
for(i=0;i<items.length;i++){var row=items[i]||{};if(needle&&blobOf(row).indexOf(needle)<0){continue;}rows.push([i,row,false]);}
for(var start=0;start<rows.length;start+=cols){any=false;
for(k=start;k<start+cols&&k<rows.length;k++){if(UI.resolveAsset(rows[k][1].c)){any=true;break;}}
for(k=start;k<start+cols&&k<rows.length;k++){rows[k][2]=any;}}
return rows;}
function render(){
if(!results){return;}
var query=input?input.value.replace(/^\s+|\s+$/g,""):"",needle=query.toLowerCase(),rows=collect(needle);
lastCols=colsNow();
while(results.firstChild){results.removeChild(results.firstChild);}
for(var n=0;n<rows.length;n++){var row=rows[n][1],ph=rows[n][2];
results.appendChild(UI.cardNode({id:"s"+rows[n][0],title:row.t,summary:row.s,url:row.u,cover:row.c,sourceLabel:row.src_label,author:row.a,time:row.p,zones:row.z,jump:row.pg},{needle:query,placeholder:ph}));}
if(counter){counter.textContent=needle?("匹配 "+rows.length+" / "+items.length):(items.length?("共 "+items.length+" 条"):"");}
if(empty){empty.hidden=rows.length>0;empty.textContent=items.length?"没有匹配的内容。":"索引为空：先运行 web-read 抓取，或执行 run 生成今日简报。";}
}
function init(){if(input){input.addEventListener("input",render,false);input.addEventListener("search",render,false);input.addEventListener("keydown",function(ev){if(ev.keyCode===27){input.value="";render();}},false);}
doc.addEventListener("click",function(ev){var node=ev.target;while(node&&node!==doc&&!(node.getAttribute&&node.getAttribute("data-cols"))){node=node.parentNode;}if(node&&node!==doc&&colsNow()!==lastCols){render();}},false);
window.addEventListener("resize",function(){if(colsNow()!==lastCols){render();}},false);
render();}
if(doc.readyState==="loading"){doc.addEventListener("DOMContentLoaded",init,false);}else{init();}
})();
