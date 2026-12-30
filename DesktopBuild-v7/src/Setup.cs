using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Drawing;
using System.Windows.Forms;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Text;
using System.Threading;
[assembly:AssemblyTitle("MusicWorkbench V7 Setup")]
[assembly:AssemblyProduct("MusicWorkbench Desktop")]
[assembly:AssemblyVersion("7.0.1.0")]

internal sealed class Install:Form {
 static string hash="__SHA__";
 const string name="MusicWorkbench";
 TextBox folder=new TextBox();
 ProgressBar progress=new ProgressBar();
 Button install=new Button(),locate=new Button();
 CheckBox shortcut=new CheckBox();
 Label detail=new Label();
 bool active=false,finished=false;
 string target;

 [STAThread] public static int Main(string[] args){
  Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
  if(args.Length==1 && args[0]=="--verify-package"){
   string test=Path.Combine(Path.GetTempPath(),"MW-portable-"+Guid.NewGuid().ToString("N").Substring(0,8));
   try{
    Directory.CreateDirectory(test);
    Extract(Path.Combine(test,name),null);
    File.WriteAllText(Path.Combine(test,"verified.txt"),hash);
    return 0;
   }catch(Exception e){File.WriteAllText(Path.Combine(test,"verify-failure.txt"),e.ToString());return 1;}
  }
  using(var app=new Install()){Application.Run(app);}
  return 0;
 }
 public Install(){
  Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
  Text="安装 MusicWorkbench V7";
  Font=new Font("Microsoft YaHei UI",10);
  ClientSize=new Size(610,386);
  StartPosition=FormStartPosition.CenterScreen;
  FormBorderStyle=FormBorderStyle.FixedDialog;
  MaximizeBox=false;
  BackColor=Color.FromArgb(23,41,43);
  ForeColor=Color.White;
  var heading=new Label{Text="MusicWorkbench   /   V7",Font=new Font("Segoe UI",22,FontStyle.Bold),ForeColor=Color.FromArgb(151,234,207)};
  heading.SetBounds(26,22,560,46);
  var intro=new Label{Text="吉他扒谱、分轨和校谱  ·  Windows 64 位\r\n内含本地模型和运行环境。请选择可写的短目录，建议预留 8 GB 空间。"};
  intro.SetBounds(32,85,550,58);
  folder.SetBounds(33,153,438,35);
  folder.Text=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs",name+"V7.0.1");
  locate.SetBounds(482,150,92,33);
  locate.Text="选择位置";
  locate.FlatStyle=FlatStyle.Flat;
  locate.Click+=(s,e)=>{
   using(var d=new FolderBrowserDialog{Description="选择上级目录，程序将在其中新建 MusicWorkbenchV7 文件夹"}){
    if(d.ShowDialog(this)==DialogResult.OK)folder.Text=Path.Combine(d.SelectedPath,name+"V7");
   }
  };
  shortcut.SetBounds(33,198,424,26);
  shortcut.Text="创建桌面快捷方式";shortcut.Checked=true;
  progress.SetBounds(33,241,539,12);
  detail.SetBounds(32,265,545,47);
  detail.Text="只安装到所选文件夹。已有作品将保留。";
  install.SetBounds(420,315,153,43);
  install.BackColor=heading.ForeColor;install.ForeColor=BackColor;
  install.Text="开始安装";install.FlatStyle=FlatStyle.Flat;
  install.Click+=async(s,e)=>await Begin();
  Controls.AddRange(new Control[]{heading,intro,folder,locate,shortcut,progress,detail,install});
  FormClosing+=(s,e)=>{if(active)e.Cancel=true;};
 }
 static void Extract(string target,Action<int,string> report){
  target=Path.GetFullPath(target);
  string parent=Path.GetDirectoryName(target);
  if(Directory.Exists(target)||File.Exists(target))throw new IOException("该文件夹已存在。请另选新目录，或直接打开已安装的应用。");
  string stage=Path.Combine(parent,"mw-"+Guid.NewGuid().ToString("N").Substring(0,10));
  if(new DriveInfo(Path.GetPathRoot(target)).AvailableFreeSpace<1800000000L)throw new IOException("安装所需磁盘空间不足。");
  if(report!=null)report(1,"正在核对安装文件…");
  using(var blob=Assembly.GetExecutingAssembly().GetManifestResourceStream("MusicWorkbench.zip")){
   using(var sha=SHA256.Create()){
    var actual=BitConverter.ToString(sha.ComputeHash(blob)).Replace("-","").ToLowerInvariant();
    if(actual!=hash)throw new InvalidDataException("文件校验失败，请重新获取完整的安装程序。");
   }
   blob.Position=0;
   using(var zip=new ZipArchive(blob,ZipArchiveMode.Read)){
    var prefix=name+"/";
    foreach(var entry in zip.Entries){
     if(!entry.FullName.StartsWith(prefix,StringComparison.Ordinal)||entry.FullName.IndexOf(':')>=0)throw new InvalidDataException();
     string path=Path.GetFullPath(Path.Combine(stage,entry.FullName.Substring(prefix.Length)));
     if(!path.StartsWith(stage+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||path.Length+Math.Max(0,target.Length-stage.Length)>250)throw new IOException("请换用较短的安装目录。");
    }
    if(Directory.Exists(stage))throw new IOException("安装目录已被占用。");
    Directory.CreateDirectory(stage);
    int n=0,last=0;
    foreach(var entry in zip.Entries){
     string dest=Path.Combine(stage,entry.FullName.Substring(prefix.Length));
     Directory.CreateDirectory(Path.GetDirectoryName(dest));
     using(var src=entry.Open())
     using(var dst=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None,65536)){
      src.CopyTo(dst);
      if(dst.Length!=entry.Length)throw new InvalidDataException("文件长度不一致。");
     }
     int percent=2+(int)(96L*++n/zip.Entries.Count);
     if(report!=null && percent!=last){report(percent,"正在解压应用与模型    "+percent+"%");last=percent;}
    }
   }
  }
  if(!File.Exists(Path.Combine(stage,"MusicWorkbench.exe")))throw new InvalidDataException();
  Directory.Move(stage,target);
 }
 void CreateShortcut(){
  var link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"MusicWorkbench V7.lnk");
  if(File.Exists(link))link=Path.Combine(Path.GetDirectoryName(link),"MusicWorkbench V7 "+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".lnk");
  if(File.Exists(link))throw new IOException();
  var script=Type.GetTypeFromProgID("WScript.Shell");
  dynamic shell=Activator.CreateInstance(script);
  dynamic shortcutFile=shell.CreateShortcut(link);
  shortcutFile.TargetPath=Path.Combine(target,"MusicWorkbench.exe");
  shortcutFile.WorkingDirectory=target;
  shortcutFile.IconLocation=shortcutFile.TargetPath + ",0";
  shortcutFile.Save();
 }
 async Task Begin(){
  if(active)return;
  if(finished){
   try{Process.Start(new ProcessStartInfo(Path.Combine(target,"MusicWorkbench.exe")){WorkingDirectory=target,UseShellExecute=true});Close();}
   catch(Exception e){MessageBox.Show(e.Message);}
   return;
  }
  active=true;
  folder.Enabled=shortcut.Enabled=locate.Enabled=install.Enabled=false;
  try{
   target=Path.GetFullPath(folder.Text.Trim().TrimEnd('\\'));
   if(target.StartsWith(@"\\")||string.IsNullOrEmpty(Path.GetDirectoryName(target)))throw new IOException("请使用本地新文件夹。");
   await Task.Run(()=>Extract(target,(n,msg)=>BeginInvoke((Action)(()=>{progress.Value=n;detail.Text=msg;}))));
   progress.Value=100;detail.Text="已安装到 "+target;
   if(shortcut.Checked){
    try{CreateShortcut();}catch{detail.Text="应用已安装。无法创建快捷方式，请从目录打开 MusicWorkbench.exe。";}
   }
   finished=true;
   install.Text="打开工作台";
  }catch(Exception e){
   detail.Text="本次未完成。请检查路径和剩余磁盘空间。";
   folder.Enabled=shortcut.Enabled=locate.Enabled=true;
   MessageBox.Show(this,e.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);
  }finally{active=false;install.Enabled=true;}
 }
}
