function mate(resume){return signIn('업무RAG 열기',chat,resume===true)}
// 고른 기록을 자기평가 임시 저장본의 해당 답변에 덧붙인다.
async function putDraft(field,items){
 const now=await api('/status')
 if(!now.can_submit)throw Error(now.submitted?'이번 회차는 이미 제출했습니다. 고치려면 내 평가 결과에서 회수해 주세요.':'지금은 제출 기간이 아닙니다.')
 const draft=(await api('/draft')).answers
 while(draft.length<8)draft.push('')
 if(!draft[0])draft[0]=me.name
 const text=mergeWork(draft[field],items,1500)
 draft[field]=text
 await api('/draft',{answers:draft})
}
function bubble(log,m){
 const box=el(log,'div','',m.role==='me'?'answer':'bubble reply')
 el(box,'div',m.body)
 if(m.tool)el(box,'small',m.tool+(m.document?' · '+m.document:''))
 for(const c of m.citations||[])reference(box,c)
 for(const x of m.items||[])reference(box,{section:x.day,title:x.title+' ('+x.source+')',quote:x.body||x.title})
 if(m.issue&&m.fresh)button(box,m.issue.kind==='고충'?'고충 접수하기':'내부 문제로 접수하기',()=>issueBox(box,m.issue),true)
 if(m.record&&m.fresh)button(box,'업무로 기록',async()=>{
  const reply=await api('/agent/say',{text:m.record,record:true})
  bubble(log,{...reply,fresh:true})
  log.lastChild.scrollIntoView({block:'nearest'})
 })
 for(const g of m.groups||[]){
  const d=el(box,'details')
  el(d,'summary',g.name+' · '+g.count+'건 · '+g.meaning)
  const picks=g.items.map(x=>{const c=check(d,x.day+' · '+x.title,true);return[c,x]})
  const done=el(d,'p')
  button(d,'고른 기록을 자기평가 '+(g.field+1)+'번 '+questions[g.field][0]+'에 넣기',async()=>{
   const items=picks.filter(([c])=>c.checked).map(([,x])=>x)
   if(!items.length)throw Error('넣을 기록을 골라 주세요.')
   await putDraft(g.field,items)
   done.textContent='임시 저장본에 넣었습니다. 자기평가 탭에서 다듬어 제출하세요.'
  })
 }
}
async function chat(){
 const data=await api('/agent/data')
 page(me.name+'님의 업무RAG')
 button(tools,'내 업무 기록',workLog)
 button(tools,'대화 지우기',async()=>{
  if(!confirm('대화를 지울까요? 기록해 둔 업무는 남습니다.'))return
  await api('/agent/clear',{done:true})
  await chat()
 })
 button(tools,'로그아웃',mate)
 const log=el(panel,'div','','chat')
 log.setAttribute('aria-live','polite')
 bubble(log,{role:'agent',body:data.help})
 for(const m of data.messages)bubble(log,m)
 const presets=el(panel,'div','','choices')
 const input=field(panel,'업무RAG에게 말하기','textarea')
 input.rows=2
 input.maxLength=1000
 input.placeholder='예) 오늘 운영팀과 배포 점검표를 만들어 오류를 5건에서 1건으로 줄였어'
 const send=async text=>{
  if(!text.trim())throw Error('내용을 입력해 주세요.')
  const reply=await api('/agent/say',{text})
  bubble(log,{role:'me',body:text.trim()})
  bubble(log,{...reply,fresh:true})
  input.value=''
  log.lastChild.scrollIntoView({block:'nearest'})
  input.focus()
 }
 const half=new Date().getMonth()<6?'상반기':'하반기'
 for(const c of [half+' 업무 분석해줘','최근에 뭐 했지?','협업한 일 찾아줘','평가 기준 알려줘'])button(presets,c,()=>send(c))
 const go=button(panel,'보내기',()=>send(input.value),true)
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();go.click()}}
 log.lastChild.scrollIntoView({block:'nearest'})
 input.focus()
}
mate(true).catch(failed)
