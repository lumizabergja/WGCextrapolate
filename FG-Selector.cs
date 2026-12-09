using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
class Selector : Form {
    ComboBox engine=new ComboBox();
    TrackBar scale=new TrackBar();
    Label value=new Label();
    Button launch=new Button();
    Label status=new Label();
    Process active;
    int previous=2;
    int[] percentages={100,100,35};
    string[] folders={"nvofa2","nvofa4","dis"};
    Selector(){
        Text="FG - Motion Engine";
        ClientSize=new Size(450,244);FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.FromArgb(24,26,31);ForeColor=Color.White;
        Font=new Font("Segoe UI",10);
        Label title=new Label{Text="Motion estimation engine",Left=18,Top=14,Width=405,Height=24};
        engine.SetBounds(18,41,414,30);engine.DropDownStyle=ComboBoxStyle.DropDownList;
        engine.Items.AddRange(new object[]{"NVOFA 2x2 FAST","NVOFA 4x4 FAST","DIS software flow"});
        engine.SelectedIndex=2;
        Label l=new Label{Text="Motion analysis resolution",Left=18,Top=84,Width=290,Height=24};
        value.SetBounds(330,84,102,24);value.TextAlign=ContentAlignment.MiddleRight;
        scale.SetBounds(12,112,425,44);scale.Minimum=10;scale.Maximum=100;
        scale.TickFrequency=10;scale.SmallChange=1;scale.LargeChange=5;scale.Value=35;
        launch.Text="Open FG";launch.SetBounds(18,164,414,33);
        status.SetBounds(18,203,414,38);status.Text="NvFBC CUDA PID only. No backend fallback.";
        Controls.AddRange(new Control[]{title,engine,l,value,scale,launch,status});
        scale.ValueChanged+=(s,e)=>{percentages[engine.SelectedIndex]=scale.Value;UpdateLabel();};
        engine.SelectedIndexChanged+=(s,e)=>{
            if(engine.SelectedIndex<0)return;
            percentages[previous]=scale.Value;previous=engine.SelectedIndex;
            scale.Value=percentages[previous];UpdateLabel();
        };
        launch.Click+=(s,e)=>Open();
        Timer timer=new Timer{Interval=250};timer.Tick+=(s,e)=>{
            if(active!=null && active.HasExited){
                active.Dispose();active=null;
                engine.Enabled=scale.Enabled=launch.Enabled=true;
                status.Text="FG closed. Select a different engine or resolution.";
            }
        };timer.Start();
        UpdateLabel();
    }
    void UpdateLabel(){value.Text=scale.Value+"%";}
    void Open(){
        try {
            if(active!=null && !active.HasExited)return;
            string basePath=AppDomain.CurrentDomain.BaseDirectory;
            string dir=Path.Combine(basePath,"engines",folders[engine.SelectedIndex]);
            string exe=Path.Combine(dir,"FG.exe");
            if(!File.Exists(exe))throw new FileNotFoundException("Selected engine missing; no fallback.",exe);
            // Preserve the original engine executable basename and private runtime.
            // If the user supplied original runtime DLLs in the package root,
            // stage missing copies in the selected engine directory.
            foreach(string name in new[]{"nvngx.dll","nvngx_latewarp.dll","sl.common.dll","sl.interposer.dll","sl.pcl.dll","sl.reflex.dll"}){
                string src=Path.Combine(basePath,name),dst=Path.Combine(dir,name);
                if(File.Exists(src)&&!File.Exists(dst))File.Copy(src,dst);
            }
            var p=new ProcessStartInfo(exe);
            p.WorkingDirectory=dir;p.UseShellExecute=false;
            p.EnvironmentVariables["FG_MOTION_PERCENT"]=scale.Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
            active=Process.Start(p);
            if(active==null)throw new InvalidOperationException("Unable to launch selected engine.");
            engine.Enabled=scale.Enabled=launch.Enabled=false;
            status.Text="Selected engine running. Close FG to change settings.";
        }catch(Exception e){MessageBox.Show(this,e.Message,"FG",MessageBoxButtons.OK,MessageBoxIcon.Error);}
    }
    [STAThread] static void Main(){Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new Selector());}
}