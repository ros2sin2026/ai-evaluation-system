function reporter(resume){return signIn('내부 문제 열기',issueHome,resume===true)}
function openCount(rows){return rows.filter(r=>r.state==='접수'||r.state==='처리 중').length}
function issueCard(parent,r,today,who=''){
 const box=el(parent,'div','','notice')
 el(box,'b','['+r.state+'] '+r.kind+' · '+time(r.created)+who)
 el(box,'p',r.body)
 if(r.section)el(box,'p','관련 규정 · '+r.section)
 if(r.due&&!r.closed)el(box,'p',(r.due<today?'⚠ 기한 지남 · ':'처리 기한 · ')+day(r.due))
 if(r.answer)el(box,'p','조치 내용 · '+r.answer)
 return box
}
async function issueHome(){
 const d=await api('/issues/data')
 page('무엇을 고치면 좋을까요?')
 button(tools,'새로고침',issueHome)
 button(tools,'로그아웃',reporter)
 issueForm(panel,d,{kind:'업무 개선',body:''},issueHome)

 if(d.tasks.length){
  el(panel,'h3','내가 처리할 문제 '+openCount(d.tasks)+'건','group')
  for(const r of d.tasks){
   const box=issueCard(panel,r,d.today)
   if(r.closed)continue
   const answer=field(box,'조치 내용(작성자에게 전달)','textarea')
   answer.rows=3
   answer.maxLength=1000
   const title=r.kind==='고충'?null:field(box,'전 직원에게 공개할 제목(비우면 공개하지 않음)')
   if(title){title.maxLength=100;title.placeholder='예) 배포 승인 단계를 3단계에서 2단계로 줄임'}
   const row=el(box,'div','','row')
   const send=async done=>{
    if(answer.value.trim().length<10)throw Error('조치 내용을 10자 이상 적어 주세요.')
    if(!confirm(title&&title.value.trim()?'제목과 조치 내용을 전 직원에게 공개합니다. 작성자가 드러나는 내용이 없는지 확인했나요?':'처리 결과를 저장할까요?'))return
    await api('/issues/resolve',{id:r.id,done,answer:answer.value,title:title?title.value:''})
    await issueHome()
   }
   button(row,'조치하지 않음',()=>send(false))
   button(row,'조치 완료',()=>send(true),true)
  }
 }

 if(d.mine.length){
  el(panel,'h3','내가 알린 문제 '+d.mine.length+'건','group')
  for(const r of d.mine){
   const box=issueCard(panel,r,d.today)
   if(r.state==='접수')button(box,'접수 취소',async()=>{
    if(!confirm('접수를 취소할까요?'))return
    await api('/issues/cancel',{id:r.id})
    await issueHome()
   })
  }
 }

 el(panel,'h3','공개된 처리 결과 '+d.board.length+'건','group')
 if(!d.board.length)el(panel,'p','아직 공개된 처리 결과가 없습니다.')
 for(const r of d.board){
  const box=el(panel,'details')
  el(box,'summary','['+r.state+'] '+r.title+' · '+time(r.closed))
  el(box,'p',r.answer)
  if(r.section)el(box,'p','관련 규정 · '+r.section)
 }
 if(d.manage)manageIssues(d)
}
function manageIssues(d){
 const m=d.manage
 el(panel,'h3','문제 관리 · 관리자용','group')
 tiles(panel,[['담당자 지정 필요',m.items.filter(r=>r.state==='접수').length+'건'],['처리 중',m.items.filter(r=>r.state==='처리 중').length+'건'],
  ['기한 지남',m.items.filter(r=>!r.closed&&r.due&&r.due<d.today).length+'건'],['처리 중인 고충',m.grievances+'건']])
 if(m.sections.length)bars(panel,'어떤 규정에서 문제가 많은가',m.sections.slice(0,8),m.sections[0][1],n=>n+'건')
 const choose=(parent,label,value)=>{
  const s=field(parent,label,'select')
  s.add(new Option('선택',''))
  for(const p of m.people)s.add(new Option(personLabel(p)+' ('+p.number+') · '+p.team,p.id))
  s.value=value||''
  return s
 }
 const care=fold('고충 담당자 · '+(m.officer?personLabel(m.people.find(p=>p.id===m.officer)||{name:'퇴사한 직원'}):'지정 필요'))
 el(care,'p','고충 내용은 담당자만 봅니다. 관리자에게는 건수만 보입니다. 담당자를 바꿔도 이미 접수된 고충은 처음 담당자가 계속 처리합니다.')
 const officer=choose(care,'담당자',m.officer)
 button(care,'고충 담당자 지정',async()=>{
  if(!officer.value)throw Error('담당자를 선택해 주세요.')
  await api('/admin/officer',{employee:Number(officer.value)})
  await issueHome()
 },true)
 for(const r of m.items){
  const box=issueCard(panel,r,d.today,' · '+(r.name?r.name+' · '+r.team:'익명'))
  if(r.closed)continue
  const row=el(box,'div','','fields'), owner=choose(row,'처리 담당자',r.owner), due=field(row,'처리 기한')
  due.type='date'
  due.min=d.today
  due.value=r.due||''
  button(box,r.owner?'담당자·기한 변경':'담당자 지정',async()=>{
   if(!owner.value||!due.value)throw Error('담당자와 기한을 정해 주세요.')
   await api('/admin/issue',{id:r.id,owner:Number(owner.value),due:due.value})
   await issueHome()
  },true)
 }
}
reporter(true).catch(failed)
