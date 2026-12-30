// Small local vocabulary for the private workbench path. Never translate
// project names, note values, user input, or instrument preset names.
const strings = new Map(Object.entries({
  'Playback unavailable. Reopen the project.':'暂时无法播放，请重新打开谱面。',
  'Choose a playable string and fret for this pitch.':'请为当前音高选择可弹奏的弦和品位。',
  'Shorten the note overlapping the next attack on this string.':'本弦上的两个音符重叠，请缩短前一个音的时值。',
  'Two notes occupy the same lane. Move or remove one first.':'同一位置有两个音符，请移动或移除其中一个。',
  'This draft changed in another window. Save a new version to keep your edits.':'另一个窗口已更改草稿，请另存新版本以保留当前修改。',
  'Score editor':'校谱','No changes':'未修改','Versions':'版本','Save':'保存','version':'版本',
  'Saving draft…':'保存草稿中…','Draft saved':'草稿已存','Draft not saved':'草稿未保存',
  'Draft restored':'已恢复草稿','Restored your local draft':'已恢复本机草稿',
  'Back to studio':'回到谱面','Versions and drafts':'历史版本和草稿','Save version':'保存版本',
  'Open any version to continue from it. Drafts stay with their original version.':'打开任意版本继续编辑。每份草稿跟随原版本保留。',
  'Discard draft':'丢弃草稿','Discard this draft?':'丢弃这份草稿？',
  'All saved versions will remain available.':'已保存的版本都会保留。','Discard changes':'丢弃修改',
  'Save a version':'保存新版本','Version name':'版本名称',
  'Save all parts together. Open Export in the studio for MIDI, Guitar Pro and PDF files.':'保存后可在谱面页点「导出」，下载 MIDI、Guitar Pro 或 PDF 文件。',
  'Checking the score':'正在检查谱面','Writing the Guitar Pro score and parts':'正在写入 Guitar Pro 文件',
  'Finalizing the score and MIDI':'正在完成谱面和 MIDI','Close dialog':'关闭',
  'Bar':'小节','Jump to bar':'跳到小节','Previous bar':'上一小节','Next bar':'下一小节',
  'Play or pause (Space)':'播放或暂停（空格）','Playback speed':'播放速度','Loop displayed bars':'循环当前小节',
  'Instrument':'乐器','Key of 1':'简谱调号','Tab':'六线谱','Sheet':'五线谱','Grid':'网格','Snap grid':'吸附网格',
  'Select and move notes (V)':'选择或移动音符（V）','Draw a note (P)':'添加音符（P）',
  'Undo (⌘Z)':'撤销（Ctrl+Z）','Redo (⇧⌘Z)':'重做（Ctrl+Shift+Z）',
  'Copy selection (⌘C)':'复制（Ctrl+C）','Paste at cursor (⌘V)':'粘贴（Ctrl+V）',
  'Delete selection':'删除所选音符','Quantize':'量化','Quantize starts and lengths (Q)':'量化起点和时值（Q）',
  'Show more bars':'显示更多小节','Show fewer bars':'放大谱面','Editor shortcuts':'编辑器快捷键',
  'Inspector':'音符属性','Selection':'选中音符','Part sound':'试听音色','Select all in view':'选择当前可见音符',
  'Select a note in either view to edit pitch, timing and dynamics.':'在谱面或下方钢琴卷帘中选择音符，调整音高、时值和力度。',
  'Pitch':'音高','Beat in bar':'小节内位置','Length · beats':'时值（拍）','Velocity':'力度',
  'String':'弦','Fret':'品','Technique':'技巧','Normal':'普通','Bend':'推弦','Bend · semitones':'推弦（半音）',
  'Hammer-on':'击弦','Pull-off':'勾弦','Slide':'滑音','Vibrato':'揉弦','Palm mute':'闷音','Release':'回落','Let ring':'延音',
  'Transpose':'移调','Shift by grid':'按网格移动','Down one semitone':'降半音','Up one semitone':'升半音',
  'Move left':'左移','Move right':'右移','Check the value and range.':'请检查输入值和允许范围。',
  'This pitch cannot be played on that string.':'所选弦无法弹出这个音高。',
  'Choose a compatible next fret on the same string.':'请在同一根弦上选择可衔接的下一个品位。',
  'Choose a fretted note for a bend.':'推弦需要按品，不能使用空弦。',
  'No free string for this note. Shorten a hold or move the note.':'没有空闲的弦，请缩短延音或移动音符。',
  'Outside this instrument’s range.':'超出当前调弦的音域。','Keep the note inside the recording.':'请把音符放在录音时间范围内。',
  'Use a velocity from 1 to 127.':'力度范围为 1–127。',
  'Projects':'谱库','Project library':'本机谱库','Open score editor':'打开校谱编辑器',
  'Export':'导出','Guitar Pro score':'Guitar Pro 乐谱','Full MIDI':'完整 MIDI','Score PDF':'乐谱 PDF',
  'Note timings':'音符时间表','Legacy score':'旧版乐谱','Practice video':'练习视频',
  'Import':'导入','recording':'录音','Import recording':'导入录音','Listen to this instrument':'单听吉他轨',
  'Transcription details':'识别详情','Solo':'独奏','Guide and keyboard shortcuts':'帮助与快捷键'
}));
export function localized(value){return strings.get(value)??value}

function translate(element) {
  if(!element)return;
  for(const node of element.childNodes){
    if(node.nodeType!==Node.TEXT_NODE)continue;
    const token=node.nodeValue.trim();
    if(strings.has(token))node.nodeValue=node.nodeValue.replace(token,strings.get(token));
  }
  for(const attr of ['aria-label','title']){
    const text=element.getAttribute(attr);
    if(strings.has(text))element.setAttribute(attr,strings.get(text));
  }
}

export function labelEditor(root) {
  root.querySelectorAll('.edName strong,#edStatus,#edHistory span,#edSave span,button,label,select,'+
    '#edTech option,.edFields p,.edEyebrow,.edMoves span,h2,form p,#edDialog>p').forEach(translate);
}
export function labelStudio() {
  document.querySelectorAll('header #library,header #library span,#editorOpen,#editorOpen span,#import,#import span,'+
    '#export,#gp,#gp5,#scoreMidi,#scorePdf,#timings,#film,#solo,#details,#help').forEach(translate);
}
