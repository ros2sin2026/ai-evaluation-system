const itemNames={result:'업무 성과(달성률 %)',attendance:'출퇴근(정시 비율 %)',ai:'AI 활용(쓴 날 비율 %)'}
function assessor(resume){return signIn('AI 평가 열기',board,resume===true)}
function standardText(s){
 return'근무 '+s.start+'~'+s.end+' · 허용 '+s.grace+'분\n'+Object.keys(itemNames).map(k=>itemNames[k]+' · 비중 '+s.weights[k]+'% · 2점 '+s.cutoffs[k][0]+' / 3점 '+s.cutoffs[k][1]+' / 4점 '+s.cutoffs[k][2]+' / 5점 '+s.cutoffs[k][3]+' 이상').join('\n')
}
async function board(){
 const data=await api('/ai/data')
 page('담당 직원 '+data.people.length+'명')
 button(tools,'새로고침',board)
 button(tools,'로그아웃',assessor)
 aiOverview(panel,data.admin)
 el(panel,'p',AI_NOTE)
 const rule=el(panel,'details','','guide')
 el(rule,'summary','적용 중인 AI 평가 기준 · v'+data.version)
 el(rule,'p',standardText(data.standard)+'\n휴가·병가·출장·휴직은 빼고 계산하며, 자료가 부족한 항목은 점수를 매기지 않습니다. 야근은 점수에 반영하지 않습니다.')
 if(data.admin)manageAi(data)
 if(!data.people.length)el(panel,'p','담당 직원이 없습니다. 관리자가 담당 평가자로 지정하면 평가를 만들 수 있습니다.')
 const now=new Date(), first=now.getMonth()<6?'01-01':'07-01', last=now.getMonth()<6?'06-30':'12-31'
 for(const p of data.people){
  const card=el(panel,'div','','group')
  el(card,'h3',personLabel(p)+' ('+p.number+') · '+p.team)
  el(card,'p','출퇴근·AI 사용 '+p.days+'일 · 성과 지표 '+p.goals+'개 · 확정한 평가 '+p.done.length+'건')
  const box=el(card,'div','','fields'), start=field(box,'평가 시작일'), end=field(box,'평가 종료일')
  start.type=end.type='date'
  start.value=now.getFullYear()+'-'+first
  end.value=now.getFullYear()+'-'+last
  const output=el(card,'div')
  let periodVersion=0
  start.oninput=end.oninput=()=>{periodVersion++;output.replaceChildren()}
  button(card,'AI 평가 초안 만들기',async()=>{
   const body={employee:p.id,start:start.value,end:end.value}
   const current=periodVersion
   const result=await api('/ai/draft',body)
   if(current===periodVersion)draft(output,body,result)
  },true)
  card.append(output)
  if(p.done.length)aiResults(card,p.done)
 }
}
function draft(output,body,r){
 output.replaceChildren()
 el(output,'small',body.start+' ~ '+body.end)
 el(output,'h2',r.total===null?'평가할 자료가 없습니다':'초안 · 참고 점수 '+r.total+' / 5')
 const picks={}
 for(const i of r.items){
  const box=el(output,'div','','notice')
  el(box,'b',i.name+' · 비중 '+i.weight+'%'+(i.score===null?' · 자료 부족':' · 계산 점수 '+i.score+'점'))
  el(box,'p',[i.detail,...i.evidence].join('\n'))
  if(i.score===null)continue
  const s=field(box,'확정할 점수','select')
  for(let n=1;n<=5;n++)s.add(new Option(n+'점',n))
  s.value=i.score
  picks[i.key]=s
 }
 r.notes.forEach(n=>el(output,'p',n))
 if(r.total===null)return
 const note=field(output,'평가 의견(초안을 고쳐 쓰세요)','textarea')
 note.rows=6
 note.maxLength=1500
 note.value=r.opinion
 const seen=check(output,'원자료와 계산 근거를 확인했으며, 이 평가는 내가 결정합니다.',false)
 button(output,'평가 확정',async()=>{
  if(!seen.checked)throw Error('원자료와 계산 근거를 확인한 뒤 표시해 주세요.')
  if(!confirm('확정하면 직원이 점수, 의견, 계산 근거를 볼 수 있습니다. 확정할까요?'))return
  const scores=Object.fromEntries(Object.entries(picks).map(([k,s])=>[k,Number(s.value)]))
  await api('/ai/confirm',{...body,snapshot:r.snapshot,version:r.version,total:r.total,scores,opinion:note.value,checked:true})
  await board()
 },true)
}
function manageAi(data){
 const s=data.standard, box=fold('평가 자료 가져오기 · 출퇴근 '+data.stored.days+'일 · 지표 '+data.stored.goals+'개')
 for(const [kind,title,sample] of [['activity','출퇴근·AI 사용','사번,날짜,출근,퇴근,AI사용횟수,구분\nK1,2026-12-01,08:55,18:10,4,근무\nK1,2026-12-02,,,,휴가'],
  ['goals','업무 성과','사번,기준일,지표,목표,실적,방향\nK1,2026-12-31,처리 시간(분),30,26,낮음']]){
  el(box,'b',title)
  el(box,'p','예시\n'+sample+(kind==='activity'?'\n구분: 근무, 재택, 출장, 휴가, 병가, 휴직':'\n방향: 높음(높을수록 좋음), 낮음(낮을수록 좋음)'))
  const file=field(box,'CSV 파일'), source=field(box,'또는 붙여넣기','textarea')
  source.rows=4
  file.type='file'
  file.accept='.csv,.txt,text/csv'
  file.onchange=()=>readFile(file,source,1500000)
  button(box,title+' 저장',async()=>{
   const r=await api('/admin/ai/import',{kind,text:source.value})
   await board()
   errorBox.textContent=r.saved+'건을 저장했습니다.'
  },true)
 }
 if(data.stored.demo)button(box,'가상 직원에게 시연 자료 넣기',async()=>{
  if(!confirm('온결랩 가상 직원에게 2026년 하반기 업무 일지와 AI 평가 자료를 추가할까요? 기존 자료는 유지됩니다.'))return
  const added=await api('/admin/ai/demo',{done:true})
  await board()
  errorBox.textContent='추가한 업무 '+added.logs+'건 · 근태 '+added.days+'건 · 지표 '+added.goals+'건'
 })
 const edit=fold('AI 평가 기준 수정 · v'+data.version), top=el(edit,'div','','fields')
 const make=(parent,label,type,value)=>{const f=field(parent,label);f.type=type;f.value=value;return f}
 const start=make(top,'출근 기준','time',s.start), end=make(top,'퇴근 기준','time',s.end), grace=make(top,'허용 시간(분)','number',s.grace)
 const parts=Object.keys(itemNames).map(k=>{
  el(edit,'b',itemNames[k])
  const row=el(edit,'div','','fields')
  return[k,make(row,'비중(%)','number',s.weights[k]),s.cutoffs[k].map((c,i)=>make(row,(i+2)+'점 이상 기준','number',c))]
 })
 button(edit,'새 기준 적용',async()=>{
  if(!confirm('앞으로 만드는 평가에 새 기준을 적용할까요? 확정한 평가는 바뀌지 않습니다.'))return
  await api('/admin/ai/standard',{start:start.value,end:end.value,grace:Number(grace.value),
   weights:Object.fromEntries(parts.map(([k,w])=>[k,Number(w.value)])),cutoffs:Object.fromEntries(parts.map(([k,,c])=>[k,c.map(x=>Number(x.value))]))})
  await board()
 },true)
}
assessor(true).catch(failed)
