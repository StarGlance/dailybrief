/* DailyBrief 日期页：页内搜索、关键词高亮、回到顶部、按需构建的关注详情。ES5；无网络、无定时器。 */
(function(){"use strict";
var doc=document,UI=window.DailyBriefUI,slice=Array.prototype.slice,el=UI.el,setClass=UI.setClass,focusNoScroll=UI.focusWithoutScroll;
var cards=[],blocks=[],sections=[],SEL="article[data-search]";
function countDistinct(nodes){var seen={},count=0;for(var i=0;i<nodes.length;i++){var id=nodes[i].getAttribute("data-id")||"";if(!id){count++;continue;}if(!seen["k_"+id]){seen["k_"+id]=1;count++;}}return count;}
function clearMarks(root){var marks=root.querySelectorAll("mark.hl");for(var i=0;i<marks.length;i++){if(marks[i].parentNode){marks[i].parentNode.replaceChild(doc.createTextNode(marks[i].textContent||""),marks[i]);}}if(root.normalize){root.normalize();}}
function markIn(root,query){var walker=doc.createTreeWalker(root,NodeFilter.SHOW_TEXT,null,false),nodes=[];while(walker.nextNode()){nodes.push(walker.currentNode);}
var needle=query.toLowerCase();for(var n=0;n<nodes.length;n++){var text=nodes[n].nodeValue||"",lower=text.toLowerCase(),idx=lower.indexOf(needle);if(idx<0){continue;}var frag=doc.createDocumentFragment(),pos=0;
while(idx>=0){if(idx>pos){frag.appendChild(doc.createTextNode(text.slice(pos,idx)));}var mark=doc.createElement("mark");mark.className="hl";mark.textContent=text.slice(idx,idx+needle.length);frag.appendChild(mark);pos=idx+needle.length;idx=lower.indexOf(needle,pos);}
if(pos<text.length){frag.appendChild(doc.createTextNode(text.slice(pos)));}if(nodes[n].parentNode){nodes[n].parentNode.replaceChild(frag,nodes[n]);}}}
function applyFilter(){var input=doc.getElementById("q"),query=input?input.value.replace(/^\s+|\s+$/g,""):"",needle=query.toLowerCase(),visibleNodes=[],total=countDistinct(cards);
for(var i=0;i<cards.length;i++){var card=cards[i],hit=!needle||(card.getAttribute("data-search")||"").toLowerCase().indexOf(needle)>=0;clearMarks(card);card.hidden=!hit;if(hit){visibleNodes.push(card);}}
var visible=countDistinct(visibleNodes);if(needle){for(var j=0;j<cards.length;j++){if(!cards[j].hidden){markIn(cards[j],query);}}}
for(var b=0;b<blocks.length;b++){blocks[b].hidden=!blocks[b].querySelector(SEL+":not([hidden])");}for(var s=0;s<sections.length;s++){sections[s].hidden=!sections[s].querySelector(SEL+":not([hidden])");}
var counter=doc.getElementById("q-count");if(counter){counter.textContent=needle?("匹配 "+visible+" / "+total):(total?("共 "+total+" 条"):"");}
var noresult=doc.getElementById("noresult");if(noresult){noresult.hidden=!(needle&&visible===0&&total>0);}var toc=doc.querySelector(".toc");if(toc){toc.hidden=!!needle;}}
function initTop(){var button=doc.getElementById("to-top");if(!button){return;}button.onclick=function(){var behavior=UI.prefersReducedMotion()?"auto":"smooth";try{window.scrollTo({top:0,behavior:behavior});}catch(e){window.scrollTo(0,0);}};var update=function(){button.hidden=(window.pageYOffset||0)<400;};window.addEventListener("scroll",update,false);update();}
function initImageFallback(){doc.addEventListener("error",function(ev){var img=ev.target;if(!img||img.tagName!=="IMG"){return;}UI.failImage(img);},true);}
var pageData=UI.readData(),detailData=pageData.details||{},detailCache={},detail={view:null,trigger:null,scrollTop:0,background:[]};
var FOCUSABLE='a[href],button:not([disabled]),[tabindex]:not([tabindex="-1"])';
function focusableIn(root){var nodes=root.querySelectorAll(FOCUSABLE),out=[];for(var i=0;i<nodes.length;i++){if(!nodes[i].hidden&&nodes[i].getClientRects().length){out.push(nodes[i]);}}return out;}
function initial(name){var compact=String(name||"").replace(/\s+/g,""),first=compact?compact.charAt(0):"?";return first>="a"&&first<="z"?first.toUpperCase():first;}
function avatarNode(name,asset){var avatar=el("span","avatar");avatar.setAttribute("aria-hidden","true");var src=UI.resolveAsset(asset);
if(src){var img=el("img","avatar-img");img.src=src;img.alt="";img.decoding="async";img.addEventListener("error",function(){if(img.parentNode){img.parentNode.removeChild(img);}avatar.appendChild(el("span","avatar-fallback",initial(name)));},false);avatar.appendChild(img);}else{avatar.appendChild(el("span","avatar-fallback",initial(name)));}
return avatar;}
function buildDetail(id,data){var items=data.i||[],total=typeof data.t==="number"?data.t:items.length,view=el("div","detail-view"),titleId="detail-title-"+id.split("-")[1];
view.id=id;view.hidden=true;view.setAttribute("role","dialog");view.setAttribute("aria-modal","true");view.setAttribute("aria-labelledby",titleId);
var headInner=el("div","detail-head-inner"),headBox=el("div","detail-head-box"),back=el("button","backbtn","← 返回");back.type="button";back.setAttribute("data-detail-close","");back.setAttribute("aria-label","返回简报");headBox.appendChild(back);
headBox.appendChild(avatarNode(data.n,data.a));
var box=el("div","detail-id"),name=el("h2","",data.n||id);name.id=titleId;box.appendChild(name);var meta=el("div","detail-meta");meta.appendChild(el("span","ptag",data.s||"来源"));
var zones=data.z||[];for(var z=0;z<zones.length;z++){meta.appendChild(el("span","ptag",zones[z]));}
meta.appendChild(el("span","pcount",total>items.length?("共 "+total+" 条 · 显示最新 "+items.length+" 条"):("共 "+total+" 条")));box.appendChild(meta);headBox.appendChild(box);headInner.appendChild(headBox);
var head=el("div","detail-head");head.appendChild(headInner);view.appendChild(head);var inner=el("div","detail-inner"),box2=el("div","person detail-person");
if(items.length){var grid=el("div","cards"),anyCover=false,i;
for(i=0;i<items.length;i++){if(UI.resolveAsset((items[i]||{}).c)){anyCover=true;break;}}
for(i=0;i<items.length;i++){var it=items[i]||{};grid.appendChild(UI.cardNode({id:it.i,title:it.t,summary:it.s,url:it.u,cover:it.c,isNew:!!it.n,sourceLabel:it.r,author:it.a,time:it.p},{className:"detail-card",placeholder:anyCover}));}
box2.appendChild(grid);}
else{box2.appendChild(el("p","empty","暂无可显示的条目。"));}
inner.appendChild(box2);view.appendChild(inner);doc.body.appendChild(view);detailCache[id]=view;return view;}
/* 锁背景滚动：先量宽度，滚动条消失导致版心变宽时补等宽内边距，页面不会重排 */
function lockScroll(){var before=doc.documentElement.clientWidth;setClass(doc.body,"detail-open",true);var after=doc.documentElement.clientWidth;if(after>before){doc.body.style.paddingRight=(after-before)+"px";}}
function unlockScroll(){setClass(doc.body,"detail-open",false);doc.body.style.paddingRight="";}
function restoreScroll(top){var node=doc.documentElement,prev=node.style.scrollBehavior;node.style.scrollBehavior="auto";try{window.scrollTo(0,top);}catch(e){}node.style.scrollBehavior=prev;}
function openDetail(trigger){if(detail.view){return;}var id=trigger.getAttribute("data-detail-target"),data=id&&detailData[id];if(!data){return;}var target=detailCache[id]||buildDetail(id,data);
detail.view=target;detail.trigger=trigger;detail.scrollTop=window.pageYOffset||doc.documentElement.scrollTop||(doc.body?doc.body.scrollTop:0)||0;detail.background=[];var bg=[doc.querySelector(".wrap"),doc.getElementById("to-top")];
for(var i=0;i<bg.length;i++){if(!bg[i]){continue;}detail.background.push(bg[i]);bg[i].setAttribute("aria-hidden","true");if("inert" in bg[i]){bg[i].inert=true;}bg[i].setAttribute("inert","");}
lockScroll();target.hidden=false;target.scrollTop=0;focusNoScroll(target.querySelector("[data-detail-close]")||focusableIn(target)[0]||null);}
function closeDetail(){if(!detail.view){return;}var view=detail.view,trigger=detail.trigger,top=detail.scrollTop,bg=detail.background;view.hidden=true;view.scrollTop=0;unlockScroll();
for(var i=0;i<bg.length;i++){bg[i].removeAttribute("aria-hidden");if("inert" in bg[i]){bg[i].inert=false;}bg[i].removeAttribute("inert");}
detail.view=null;detail.trigger=null;detail.scrollTop=0;detail.background=[];restoreScroll(top);if(trigger){focusNoScroll(trigger);}}
function initDetails(){
doc.addEventListener("click",function(ev){var node=ev.target;while(node&&node!==doc){if(node.getAttribute){if(node.getAttribute("data-detail-close")!==null){ev.preventDefault();closeDetail();return;}if(node.getAttribute("data-detail-target")){ev.preventDefault();openDetail(node);return;}}node=node.parentNode;}},false);
doc.addEventListener("keydown",function(ev){if(!detail.view){return;}var key=ev.key||"",code=ev.keyCode||ev.which||0;
if(key==="Escape"||key==="Esc"||code===27){ev.preventDefault();if(ev.stopPropagation){ev.stopPropagation();}closeDetail();return;}
if(key==="Tab"||code===9){var list=focusableIn(detail.view);if(!list.length){ev.preventDefault();return;}var first=list[0],last=list[list.length-1],active=doc.activeElement,inside=detail.view.contains?detail.view.contains(active):false;
if(ev.shiftKey){if(!inside||active===first){ev.preventDefault();last.focus();}}else if(!inside||active===last){ev.preventDefault();first.focus();}}},true);}
function init(){cards=slice.call(doc.querySelectorAll(SEL));blocks=slice.call(doc.querySelectorAll(".person"));sections=slice.call(doc.querySelectorAll(".sec"));initTop();initImageFallback();initDetails();var input=doc.getElementById("q");if(input){input.addEventListener("input",applyFilter,false);input.addEventListener("search",applyFilter,false);input.addEventListener("keydown",function(ev){if(ev.keyCode===27){input.value="";applyFilter();}},false);}applyFilter();}
if(doc.readyState==="loading"){doc.addEventListener("DOMContentLoaded",init,false);}else{init();}
})();
