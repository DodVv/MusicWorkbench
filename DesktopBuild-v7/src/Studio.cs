using System;
using System.IO;
using System.Windows.Forms;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Reflection;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Runtime.CompilerServices;
using System.Drawing;
using System.Web.Script.Serialization;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;
[assembly: AssemblyTitle("MusicWorkbench")]
[assembly: AssemblyProduct("MusicWorkbench Desktop")]
[assembly: AssemblyVersion("7.0.1.0")]
internal static class Studio {
 public static string Root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Engine");
 public static string Sdk = Path.Combine(Root,"webview");
 public static string Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"MusicWorkbench","DesktopV7");
 public static bool Test;
 static readonly object gate=new object();
 public static void Log(string msg) {
  try{lock(gate)File.AppendAllText(Path.Combine(Data,"startup.log"),DateTime.Now.ToString("s")+" "+msg+Environment.NewLine,Encoding.UTF8);}catch{}
 }
 [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
 [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd,int cmd);
 [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
 [STAThread] public static int Main(string[] args) {
  Test=args.Length==1 && args[0]=="--check-desktop";
  if(Test)Data=Path.Combine(Path.GetTempPath(),"MW-test-"+Guid.NewGuid().ToString("N"));
  try {SetProcessDpiAwarenessContext(new IntPtr(-4));}catch{}
  Application.EnableVisualStyles();
  Application.SetCompatibleTextRenderingDefault(false);
  bool owner;
  using(var mutex=new Mutex(true,@"Local\MusicWorkbenchDesktopV7"+(Test?"-test":""),out owner)){
   if(!owner){
    foreach(var p in Process.GetProcessesByName(Process.GetCurrentProcess().ProcessName)){
     if(p.Id!=Process.GetCurrentProcess().Id && p.MainWindowHandle!=IntPtr.Zero){ShowWindow(p.MainWindowHandle,9);SetForegroundWindow(p.MainWindowHandle);return 0;}
    }
    MessageBox.Show("音乐工作台正在启动，请稍候。","MusicWorkbench");return 0;
   }
   try{
    Directory.CreateDirectory(Data);
    string log=Path.Combine(Data,"startup.log");
    if(File.Exists(log)&&new FileInfo(log).Length>4000000)File.Copy(log,log+".previous",true);
    File.WriteAllText(log,"MusicWorkbench 7.0 / Windows x64\r\n",Encoding.UTF8);
    AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{
     var n=new AssemblyName(e.Name).Name;
     return n=="Microsoft.Web.WebView2.Core"||n=="Microsoft.Web.WebView2.WinForms" ?
      Assembly.LoadFrom(Path.Combine(Sdk,n+".dll")):null;
    };
    if(!File.Exists(Path.Combine(Sdk,"WebView2Loader.dll")))throw new Exception("请完整解压压缩包，保留程序旁边的 Engine 文件夹。");
    return Run();
   }catch(Exception e){
    Log(e.ToString()); if(!Test)MessageBox.Show("无法启动，请确认压缩包已完整解压。\n"+e.Message+"\n日志目录："+Data,"MusicWorkbench");
    return 1;
   }finally{mutex.ReleaseMutex();}
  }
 }
 [MethodImpl(MethodImplOptions.NoInlining)]
 static int Run(){
  CoreWebView2Environment.SetLoaderDllFolderPath(Sdk);
  using(var ui=new StudioWindow()){Application.Run(ui);return ui.Result;}
 }
}
internal sealed class ProcessTree:IDisposable {
 [StructLayout(LayoutKind.Sequential)]
 struct Limits{
  public long perProcess,perJob;
  public uint flags;
  public UIntPtr min,max;
  public uint count;
  public UIntPtr affinity;
  public uint priority,scheduling;
  public ulong r,w,o,br,bw,bo;
  public UIntPtr processLimit,jobLimit,peakProcess,peakJob;
 }
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr p,string name);
 [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job,int kind,ref Limits info,int count);
 [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
 IntPtr job;
 public ProcessTree(){
  job=CreateJobObject(IntPtr.Zero,null);
  var x=new Limits{flags=8192};
  if(job==IntPtr.Zero||!SetInformationJobObject(job,9,ref x,Marshal.SizeOf(x)))throw new Exception("无法初始化进程管理。");
 }
 public Process Start(ProcessStartInfo info){
  var p=Process.Start(info);
  if(!AssignProcessToJobObject(job,p.Handle)){try{p.Kill();}catch{}throw new Exception("系统拒绝托管引擎进程。");}
  p.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)Studio.Log(e.Data);};
  p.OutputDataReceived+=(s,e)=>{if(e.Data!=null)Studio.Log(e.Data);};
  p.BeginErrorReadLine();p.BeginOutputReadLine();
  return p;
 }
 public void Dispose(){if(job!=IntPtr.Zero){CloseHandle(job);job=IntPtr.Zero;}}
}
internal sealed class StudioWindow:Form {
 readonly WebView2 view=new WebView2();
 readonly Panel splash=new Panel();
 readonly Label state=new Label();
 readonly Label title=new Label();
 readonly System.Windows.Forms.Timer watch=new System.Windows.Forms.Timer();
 readonly string data=Studio.Data, root=Studio.Root;
 readonly ProcessTree children=new ProcessTree();
 readonly List<Process> engines=new List<Process>();
 readonly ToolStripStatusLabel info=new ToolStripStatusLabel("正在准备…");
 int web,score;
 string token;
 bool closing=false,allowExit=false,ready=false;
 public int Result=1;
 public StudioWindow(){
  Text="MusicWorkbench   ·   吉他扒谱与分轨   V7";
  Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
  StartPosition=FormStartPosition.CenterScreen;
  Font=new Font("Microsoft YaHei UI",10);
  MinimumSize=new Size(860,600);
  Size=new Size(Math.Min(1480,Screen.PrimaryScreen.WorkingArea.Width-60),Math.Min(954,Screen.PrimaryScreen.WorkingArea.Height-64));
  BackColor=Color.FromArgb(23,41,43);
  if(Width<1100||Height<680)WindowState=FormWindowState.Maximized;
  var status=new StatusStrip{BackColor=BackColor,ForeColor=Color.FromArgb(200,227,221),SizingGrip=false,Padding=new Padding(12,2,12,2)};
  status.Items.Add(new ToolStripStatusLabel("  MUSIC WORKBENCH   /   V7     "){ForeColor=Color.FromArgb(146,224,195)});
  status.Items.Add(info);
  status.Items.Add(new ToolStripStatusLabel(){Spring=true});
  var storage=new ToolStripStatusLabel("  作品数据目录  "){IsLink=true,LinkColor=Color.White,LinkBehavior=LinkBehavior.NeverUnderline};
  storage.Click+=(s,e)=>Process.Start("explorer.exe","\""+data+"\"");
  status.Items.Add(storage);
  var docs=new ToolStripStatusLabel("  使用说明  "){IsLink=true,LinkColor=Color.White,LinkBehavior=LinkBehavior.NeverUnderline};
  docs.Click+=(s,e)=>{string f=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"使用说明.txt");if(File.Exists(f))Process.Start(f);};
  status.Items.Add(docs);
  view.Dock=DockStyle.Fill;view.DefaultBackgroundColor=BackColor;
  splash.Dock=DockStyle.Fill;
  title.Text="MusicWorkbench";title.TextAlign=ContentAlignment.MiddleCenter;
  title.Font=new Font("Segoe UI Semibold",29,FontStyle.Bold);
  title.ForeColor=Color.FromArgb(154,230,205);
  state.ForeColor=Color.White;state.TextAlign=ContentAlignment.MiddleCenter;
  state.Text="正在准备本地工作台…";
  splash.Controls.Add(title);splash.Controls.Add(state);
  splash.Resize+=(s,e)=>{
   title.SetBounds(0,splash.Height/2-102,splash.Width,76);
   state.SetBounds(20,splash.Height/2-16,splash.Width-40,78);
  };
  Controls.Add(view);Controls.Add(splash);Controls.Add(status);splash.BringToFront();
  Shown+=async(s,e)=>await Boot();
  FormClosing+=Finish;
  watch.Interval=4000;
  watch.Tick+=(s,e)=>{
   if(ready&&engines.Exists(proc=>proc.HasExited)){
    watch.Stop(); info.Text="引擎意外退出，请重启程序";
    MessageBox.Show(this,"本地服务意外退出，请保存能保存的内容后重新打开工作台。可在作品数据目录查看 startup.log。","MusicWorkbench");
   }
  };
 }
 string Base(int port){return "http://127.0.0.1:"+port;}
 static bool Available(int port){
  var listener=new TcpListener(IPAddress.Loopback,port);
  try{listener.ExclusiveAddressUse=true;listener.Start();return true;}catch(SocketException){return false;}finally{listener.Stop();}
 }
 Dictionary<string,object> Health(int port){
  try{
   var h=(HttpWebRequest)WebRequest.Create(Base(port)+"/api/workbench-health");
   h.Proxy=null;h.Timeout=1300;h.ReadWriteTimeout=1300;h.KeepAlive=false;
   using(var r=h.GetResponse())using(var stream=new StreamReader(r.GetResponseStream()))return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(stream.ReadToEnd());
  }catch{return null;}
 }
 bool Up(int port,int peer,string name){
  var x=Health(port);
  return x!=null && x.ContainsKey("app") && (string)x["app"]==name && Convert.ToInt32(x["peer"])==peer;
 }
 void Launch(string version,string cwd,string args){
  var python=Path.Combine(root,"runtime",version,"python.exe");
  var pi=new ProcessStartInfo(python,"-B -X utf8 -u "+args){
    UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Path.Combine(root,cwd),
    RedirectStandardError=true,RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
  var env=pi.EnvironmentVariables;
  foreach(string k in new[]{"PYTHONHOME","PYTHONPATH","VIRTUAL_ENV","NODE_OPTIONS","NODE_PATH","PYTHONSTARTUP","PYTHONINSPECT","FFMPEG_PATH"})env.Remove(k);
  env["PYTHONUTF8"]="1";env["PYTHONNOUSERSITE"]="1";env["PYTHONDONTWRITEBYTECODE"]="1";
  env["OMP_NUM_THREADS"]="4";env["MKL_NUM_THREADS"]="4";
  env["MW_ROOT"]=data;env["MW_SECRET"]=token;env["MW_WEB_PORT"]=web.ToString();env["MW_SCORE_PORT"]=score.ToString();env["MW_MANAGED"]="1";
  env["TORCH_HOME"]=Path.Combine(root,"runtime","torch");
  env["PATH"]=Path.Combine(root,"runtime","ffmpeg","bin")+";"+Path.Combine(root,"runtime","node")+";"+Path.GetDirectoryName(python)+";"+Environment.SystemDirectory+";"+Environment.GetFolderPath(Environment.SpecialFolder.Windows);
  engines.Add(children.Start(pi));
 }
 async Task Boot(){
  try{
   string ver=CoreWebView2Environment.GetAvailableBrowserVersionString();
   Studio.Log("WebView2 "+ver);
   for(int port=19765;port<19964;port+=2){
    if(Available(port)&&Available(port+1)){web=port;score=port+1;break;}
   }
   if(web==0)throw new Exception("找不到空闲的本机端口。");
   var bytes=new byte[32];using(var rng=RandomNumberGenerator.Create())rng.GetBytes(bytes);
   token=BitConverter.ToString(bytes).Replace("-","");
   Studio.Log("Local ports "+web+" "+score);
   Launch("py312","Fretveil","run.py --port "+score);
   Launch("py313","sound-sketch","server.py --port "+web+" --data-dir \""+Path.Combine(data,"sketch")+"\"");
   info.Text="本地引擎启动中";
   state.Text="正在加载扒谱和分轨引擎…\n首次打开可能需要一两分钟";
   var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(data,"WebView"),null);
   if(closing)return;
   await view.EnsureCoreWebView2Async(env);
   if(closing)return;
   var core=view.CoreWebView2;
   core.Settings.AreDevToolsEnabled=false;
   core.Settings.IsStatusBarEnabled=false;
   core.Settings.IsPasswordAutosaveEnabled=false;
   core.Settings.IsGeneralAutofillEnabled=false;
   core.Settings.IsWebMessageEnabled=false;
   core.NewWindowRequested+=(s,e)=>{
    e.Handled=true;
    if(Trusted(e.Uri))core.Navigate(e.Uri);
   };
   core.NavigationStarting+=(s,e)=>{if(!Trusted(e.Uri))e.Cancel=true;};
   core.PermissionRequested+=(s,e)=>{e.State=CoreWebView2PermissionState.Deny;};
   core.ProcessFailed+=(s,e)=>Studio.Log("WebView "+e.ProcessFailedKind);
   core.DownloadStarting+=(s,e)=>{
    if(!Trusted(e.DownloadOperation.Uri)&&!e.DownloadOperation.Uri.StartsWith("blob:http://127.0.0.1:"))e.Cancel=true;
   };
   var wait=Stopwatch.StartNew();
   bool ok=false;
   while(!closing&&wait.Elapsed.TotalSeconds<180){
    if(engines.Exists(p=>p.HasExited))throw new Exception("本地引擎启动失败。请确认已完整解压所有文件。");
    bool a=false,b=false;
    await Task.Run(()=>{a=Up(web,score,"Sound Sketch");b=Up(score,web,"Fretveil");});
    if(closing)return;
    if(a&&b){ok=true;break;}
    state.Text=(a?"分轨已就绪":"加载分轨")+"   ·   "+(b?"扒谱已就绪":"加载扒谱")+"\n已等待 "+(int)wait.Elapsed.TotalSeconds+" 秒";
    await Task.Delay(500);
   }
   if(closing)return;
   if(!ok)throw new Exception("本地引擎启动超时。");
   core.NavigationCompleted+=async(s,e)=>{
    if(closing)return;
    if(!e.IsSuccess){Studio.Log("Navigation "+e.WebErrorStatus);return;}
    if(!ready){
     ready=true;Result=0;
     splash.Hide();view.Focus();info.Text="本机运行    ·    分轨与扒谱已连接";
     watch.Start();Studio.Log("Window ready "+core.Source);
     if(Studio.Test){
      try{
       await Task.Delay(2300);
       string report=await core.ExecuteScriptAsync("JSON.stringify({guitar:!document.querySelector('.guitar-intro').hidden, input:!!document.getElementById('file-input'), title:document.title})");
       Studio.Log("DOM "+report);
       if(!report.Contains("true")||report.Contains("false"))Result=3;
       Studio.Log("SelfCheck complete");
       await Task.Delay(1100);
      }catch(Exception ex){Studio.Log(ex.Message);Result=3;}
      allowExit=true;Close();
     }
    }
   };
   core.Navigate(Base(web)+"/#guitar");
   await Task.Delay(15000);
   if(!closing&&!ready)throw new Exception("工作台页面没有加载完成，请解压到本地短目录后重试。");
  }catch(Exception e){
   Studio.Log(e.ToString());Result=2;
   if(!closing&&!Studio.Test){
    if(e is WebView2RuntimeNotFoundException){
     if(MessageBox.Show("此电脑缺少 Microsoft Edge WebView2 运行时。打开微软官方下载页安装 Evergreen 运行时吗？安装后请重新启动工作台。","MusicWorkbench",MessageBoxButtons.YesNo)==DialogResult.Yes)
      Process.Start("https://developer.microsoft.com/microsoft-edge/webview2/");
    }else MessageBox.Show(this,e.Message+"\n\n详细日志："+Path.Combine(data,"startup.log"),"MusicWorkbench",MessageBoxButtons.OK,MessageBoxIcon.Warning);
   }
   if(!closing){allowExit=true;Close();}
  }
 }
 bool Trusted(string url){
  Uri u;
  return Uri.TryCreate(url,UriKind.Absolute,out u)&&u.Scheme=="http"&&u.Host=="127.0.0.1"&&(u.Port==web||u.Port==score);
 }
 async void Finish(object sender,FormClosingEventArgs e){
  if(allowExit||!ready||e.CloseReason==CloseReason.WindowsShutDown){closing=true;return;}
  e.Cancel=true;
  if(closing)return;
  closing=true;
  try{
   bool busy=await Task.Run(()=>{
    foreach(int port in new[]{web,score}){
     var x=Health(port);
     if(x==null||!x.ContainsKey("busy")||(bool)x["busy"])return true;
    }
    return false;
   });
   if(busy){
    if(MessageBox.Show(this,"任务正在处理或服务未响应。强制退出可能中断当前任务。\n确定仍要退出吗？","MusicWorkbench",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
   }else if(view.CoreWebView2!=null && view.CoreWebView2.Source.StartsWith(Base(score)+"/")){
    var editing=await view.CoreWebView2.ExecuteScriptAsync("!!document.getElementById('editor')");
    if(editing=="true"&&MessageBox.Show(this,"校谱界面仍在打开。请确认修改已保存。\n现在退出工作台吗？","MusicWorkbench",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
   }
   allowExit=true;
   BeginInvoke((Action)(()=>Close()));
  }catch(Exception ex){Studio.Log(ex.ToString());allowExit=true;BeginInvoke((Action)(()=>Close()));}
  finally{if(!allowExit)closing=false;}
 }
 protected override void Dispose(bool disposing){
  if(disposing){
   closing=true;watch.Stop();watch.Dispose();children.Dispose();
   foreach(var p in engines)p.Dispose();
  }
  base.Dispose(disposing);
 }
}

