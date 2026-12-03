(function(){
"use strict";
const $=(selector,root=document)=>root.querySelector(selector);
const kanban=$("#wc-kanban");
if(kanban){
  let dragged=null;
  kanban.querySelectorAll(".wc-kanban-card").forEach(card=>{
    card.addEventListener("dragstart",e=>{
      dragged=card.dataset.lead;
      card.classList.add("dragging");
      if(e.dataTransfer){e.dataTransfer.effectAllowed="move";e.dataTransfer.setData("text/plain",dragged);}
    });
    card.addEventListener("dragend",()=>{
      card.classList.remove("dragging");
      kanban.querySelectorAll(".wc-dropzone").forEach(z=>z.classList.remove("drag-active"));
    });
  });
  kanban.querySelectorAll(".wc-kanban-col").forEach(col=>{
    const zone=$(".wc-dropzone",col);
    zone.addEventListener("dragover",e=>{e.preventDefault();zone.classList.add("drag-active");});
    zone.addEventListener("dragleave",e=>{
      if(!zone.contains(e.relatedTarget))zone.classList.remove("drag-active");
    });
    zone.addEventListener("drop",async e=>{
      e.preventDefault();zone.classList.remove("drag-active");
      const id=dragged || (e.dataTransfer&&e.dataTransfer.getData("text/plain"));
      if(!id)return;
      const form=new URLSearchParams();
      form.set("lead_id",id);form.set("stage",col.dataset.stage);
      form.set("csrf",kanban.dataset.csrf);
      try{
        const response=await fetch("/funil/mover",{method:"POST",body:form,headers:{"Content-Type":"application/x-www-form-urlencoded"},credentials:"same-origin"});
        if(!response.ok)throw Error("HTTP "+response.status);
        location.reload();
      }catch(error){alert("Não foi possível mover o lead. Tente novamente.");}
    });
  });
}
const catalog=window.wcServiceCatalog || {};
function attachCatalog(selectId,priceId,monthlyId){
  const s=$("#"+selectId),p=$("#"+priceId),m=$("#"+monthlyId);
  if(!s||!p||!m)return;
  s.addEventListener("change",()=>{
    const service=catalog[s.value];
    if(!service)return;
    p.value=service.setup;
    m.value=service.monthly;
  });
}
attachCatalog("wc-deal-service","wc-deal-price","wc-deal-monthly");
attachCatalog("wc-meeting-service","wc-meeting-price","wc-meeting-monthly");
const chat=$("#wc-messages");
if(chat){
  chat.scrollTop=chat.scrollHeight;
  let current=chat.innerHTML;
  let busy=false;
  async function refresh(){
    if(document.hidden || busy)return;
    busy=true;
    try{
      const response=await fetch("/api/inbox/conversation/"+chat.dataset.lead,{credentials:"same-origin",cache:"no-store"});
      if(!response.ok)return;
      const state=await response.json();
      if(typeof state.html!=="string")return;
      if(state.html!==current){
        const nearBottom=chat.scrollHeight-chat.scrollTop-chat.clientHeight<160;
        chat.innerHTML=state.html;
        current=state.html;
        if(nearBottom)chat.scrollTop=chat.scrollHeight;
      }
    }catch(error){
      // An offline PC may temporarily lose connectivity; don't erase the conversation.
    }finally{busy=false;}
  }
  setInterval(refresh,7000);
}
})();
