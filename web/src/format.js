/** One way to show a moment or a date: exchange time, whatever the PC's own time zone. */
export function when(value,missing='—'){
 if(value==null||value==='')return missing;
 const text=String(value);
 if(/^\d{4}-\d\d-\d\d$/.test(text))return new Date(text+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'});
 if(!/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d/.test(text))return text;
 // The server works in IST, so a time without a zone is IST.
 const zoned=/(Z|[+-]\d\d:?\d\d)$/.test(text)?text:text.replace(' ','T')+'+05:30';
 const at=new Date(zoned);
 return Number.isNaN(at.getTime())?text:at.toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'})+' IST';
}

/** Indian digit grouping for an amount whose unit is written beside it. */
export function grouped(value,missing='—'){
 const n=value==null||value===''?NaN:Number(value);
 return Number.isFinite(n)?n.toLocaleString('en-IN',{maximumFractionDigits:2}):missing;
}

// The first sentence of a longer text. A full stop inside a number (0.9%) does not end it.
export function firstSentence(text){
  const m=/^[\s\S]*?[.!?](?=\s|$)/.exec(text||'');
  return m?m[0]:text||'not yet.';
}

// A list that lost as a trade says so last, after figures that can look good: its line is the last sentence.
export function lastSentence(text){
  return (text||'').trim().split(/(?<=[.!?])\s+/).pop()||'not yet.';
}
