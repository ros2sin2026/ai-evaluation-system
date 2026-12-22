function administrator(resume){return signIn('관리자 로그인',manage,resume===true)}
let managed=null
function showCode(name,code){
 page(name+'님의 개인 코드')
 el(panel,'p','이 화면을 벗어나면 다시 볼 수 없습니다. 본인에게만 안전하게 전달하세요. 이전 코드는 더 이상 쓸 수 없습니다.')
 el(panel,'code',code)
 const done=el(panel,'p')
 button(panel,'코드 복사',async()=>{await navigator.clipboard.writeText(code);done.textContent='복사했습니다.'},true)
 button(tools,'명부로 돌아가기',manage)
}
function personForm(parent,p={}){
 const box=el(parent,'div','','fields')
 const make=(label,value,max)=>{const f=field(box,label);f.value=value||'';f.maxLength=max;return f}
 const number=p.id?null:make('사번','',30)
 const name=make('이름',p.name,60), team=make('소속',p.team,60), account=make('Microsoft 계정(선택)',p.account,200)
 const admin=check(parent,'관리자 권한',p.admin||false), active=p.id?check(parent,'재직 중',p.active):null
 return()=>({name:name.value,team:team.value,account:account.value,admin:admin.checked,
  ...(p.id?{id:p.id,active:active.checked}:{number:number.value})})
}
function cycleForm(parent,c,latest){
 const box=el(parent,'div','','fields')
 const make=(label,type,value)=>{const f=field(box,label);f.type=type;f.value=value||'';return f}
 const name=make('회차 이름','text',c.name), starts=make('제출 시작일','date',c.starts), ends=make('제출 마감일','date',c.ends)
 const decide=make('평가 마감일','date',c.decide_ends), days=make('이의 제기 기간(결과 공개 다음 날부터 영업일)','number',c.appeal_days||5)
 name.maxLength=60
 days.min=1
 days.max=60
 const pin=c.id&&c.revision&&c.revision!==latest&&!c.submitted?check(parent,'최신 평가 기준 v'+latest+' 적용(현재 v'+c.revision+')',false):null
 if(!c.id)el(parent,'p','날짜는 내부 규정의 평가 일정(15일 집계, 18일 제출, 28일 확정)에 맞춰 채웠습니다. 현재 회차의 담당 배정과 최신 평가 기준 v'+latest+'을(를) 가져옵니다. 시작일이 되면 자동으로 이 회차로 바뀝니다.')
 button(parent,c.id?'회차 저장':'회차 만들기',async()=>{
  const {id}=await api('/admin/cycle',{...(c.id?{id:c.id}:{}),name:name.value,starts:starts.value,ends:ends.value,
   decide_ends:decide.value,appeal_days:Number(days.value),latest:Boolean(pin&&pin.checked)})
  managed=id
  await manage()
 },true)
}
async function manage(){
 const data=await api('/admin/data'+(managed?'/'+managed:'')), people=data.employees, active=people.filter(p=>p.active)
 page('재직 '+active.length+'명 · 담당 미배정 '+active.filter(p=>!p.evaluator).length+'명')
 button(tools,'새로고침',manage)
 button(tools,'로그아웃',administrator)

 const cycle=data.cycles.find(c=>c.id===data.cycle)
 const pick=field(panel,'관리할 평가 회차','select')
 for(const c of data.cycles)pick.add(new Option(c.name+' · '+c.state+(c.current?' · 현재':'')+' · 제출 '+c.submitted+'건',c.id))
 pick.value=data.cycle
 pick.onchange=()=>{managed=Number(pick.value);manage().catch(failed)}
 el(panel,'p',cycle.ends?'제출 '+day(cycle.starts)+' ~ '+day(cycle.ends)+' · 평가 마감 '+day(cycle.decide_ends)+' · 이의 제기 '+cycle.appeal_days+'영업일':'기간을 정하지 않은 회차입니다. 마감일 없이 제출을 받습니다.')
 cycleForm(fold('이 회차 수정'),cycle,data.latest)
 cycleForm(fold('새 회차 만들기'),data.planned,data.latest)
 const off=fold('휴일 · 영업일 계산용 '+data.holidays.length+'일')
 el(off,'p','주말과 날짜가 고정된 공휴일은 이미 뺍니다. 설날, 추석, 부처님오신날, 대체공휴일, 회사 휴일을 한 줄에 하나씩 적어 주세요.')
 const days=field(off,'휴일(예: 2027-02-08)','textarea')
 days.rows=5
 days.value=data.holidays.join('\n')
 button(off,'휴일 저장',async()=>{await api('/admin/holidays',{days:days.value});await manage()},true)

 const waiting=data.appeals.filter(a=>a.state==='접수'||a.state==='검토 중')
 if(data.appeals.length){
  const box=fold('이의 제기 · 처리 중 '+waiting.length+'건 · 전체 '+data.appeals.length+'건')
  box.parentElement.open=data.appeals.some(a=>a.state==='접수')
  for(const a of data.appeals){
   const row=el(box,'div','','person')
   el(row,'b','['+a.state+'] '+a.name+' ('+a.number+') · '+a.cycle+' · '+time(a.created)+(a.due?(a.late?' · ⚠ 답변 기한 지남 ':' · 답변 기한 ')+day(a.due):''))
   if(!waiting.includes(a))continue
   const s=field(row,'검토자(평가에 참여하지 않은 사람)','select')
   s.add(new Option('선택',''))
   for(const p of active)if(p.number!==a.number)s.add(new Option(personLabel(p)+' ('+p.number+') · '+p.team,p.id))
   s.value=a.handler||''
   button(row,a.handler?'검토자 변경':'검토자 지정',async()=>{
    if(!s.value)throw Error('검토자를 선택해 주세요.')
    await api('/admin/appeal',{id:a.id,handler:Number(s.value)})
    await manage()
   })
  }
 }

 const add=fold('직원 등록'), read=personForm(add)
 button(add,'등록하고 코드 발급',async()=>{
  const value=read(), {code}=await api('/admin/employee',value)
  if(code)showCode(value.name,code)
  else await manage()
 },true)

 if(data.unlinked.length){
  const box=fold('명부에 연결되지 않은 이전 제출 '+data.unlinked.length+'건')
  for(const r of data.unlinked){
   const row=el(box,'div','','person')
   el(row,'b',r.name+' · '+r.team+' · '+time(r.created))
   const s=field(row,'연결할 직원','select')
   s.add(new Option('선택',''))
   for(const p of people)s.add(new Option(personLabel(p)+' ('+p.number+') · '+p.team,p.id))
   button(row,'연결',async()=>{
    if(!s.value)throw Error('직원을 선택해 주세요.')
    if(!confirm('이 제출을 '+s.selectedOptions[0].text+'에게 연결할까요? 되돌릴 수 없습니다.'))return
    await api('/admin/link',{review:r.id,employee:Number(s.value)})
    await manage()
   })
  }
 }

 el(panel,'h3','직원과 담당 평가자','group')
 for(const p of people){
  const card=el(panel,'div','','person')
  el(card,'b',personLabel(p)+' ('+p.number+') · '+p.team+(p.admin?' · 관리자':'')+(p.active?'':' · 퇴사')+' · 제출 '+p.submitted+'건')
  const row=el(card,'div','','row'), l=el(row,'label','담당 평가자 '), s=el(l,'select')
  s.add(new Option('미배정',''))
  for(const e of people)if(e.id!==p.id&&(e.active||e.id===p.evaluator))
   s.add(new Option(personLabel(e)+' ('+e.number+')'+(e.active?'':' · 퇴사'),e.id))
  s.value=p.evaluator||''
  s.onchange=async()=>{
   errorBox.textContent=''
   try{await api('/admin/assign',{employee:p.id,evaluator:s.value?Number(s.value):null,cycle:data.cycle});await manage()}
   catch(e){s.value=p.evaluator||'';errorBox.textContent=e.message}
  }
  const edit=el(card,'div')
  button(row,'정보 수정',()=>{
   if(edit.firstChild)return edit.replaceChildren()
   const read=personForm(edit,p)
   button(edit,'저장',async()=>{await api('/admin/employee/update',read());await manage()},true)
  })
  if(p.active)button(row,'코드 재발급',async()=>{
   if(!confirm(p.name+'님의 기존 코드를 무효로 하고 새로 발급할까요? 본인 확인을 먼저 해 주세요.'))return
   const {code}=await api('/admin/code',{id:p.id})
   showCode(p.name,code)
  })
 }
 if(data.mvps.length){
  const box=fold('평가자별 MVP '+data.mvps.length+'명')
  for(const m of data.mvps)el(box,'p',m.name+' ('+m.number+') · 선정 '+m.evaluator+' · '+time(m.created)+'\n'+m.reason)
 }
 await editor(el(panel,'div'))
 await editor(el(panel,'div'),'handbook')
 const log=fold('감사 기록 · 최근 '+data.audit.length+'건'), table=el(log,'table')
 for(const r of [{at:null,actor:'행위자',address:'접속지',action:'행위',target:'대상'},...data.audit]){
  const tr=el(table,'tr')
  for(const v of [r.at?time(r.at):'시각',r.actor,r.address,r.action,r.target])el(tr,r.at?'td':'th',v)
 }
}
administrator(true).catch(failed)
