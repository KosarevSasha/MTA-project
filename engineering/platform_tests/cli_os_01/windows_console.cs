// Test-only Windows ConPTY transport. Compile with Add-Type on hosted Windows.
using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.ComponentModel;
using Microsoft.Win32.SafeHandles;

namespace MtaPlatformTests {
public sealed class ConsoleSession : IDisposable {
    [StructLayout(LayoutKind.Sequential)] struct Coord { public short X,Y; }
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Startup {
        public int cb; public IntPtr reserved, desktop, title;
        public int x,y,xSize,ySize,xChars,yChars,fill,flags;
        public short show, reserved2;
        public IntPtr reservedBytes, stdin,stdout,stderr;
    }
    [StructLayout(LayoutKind.Sequential)] struct StartupEx {
        public Startup startup; public IntPtr attributes;
    }
    [StructLayout(LayoutKind.Sequential)] struct ProcessInfo {
        public IntPtr process, thread; public uint pid, tid;
    }
    [DllImport("kernel32", SetLastError=true)]
    static extern bool CreatePipe(out IntPtr read,out IntPtr write,IntPtr security,uint size);
    [DllImport("kernel32")] static extern int CreatePseudoConsole(Coord size,IntPtr input,IntPtr output,uint flags,out IntPtr console);
    [DllImport("kernel32")] static extern void ClosePseudoConsole(IntPtr console);
    [DllImport("kernel32",SetLastError=true)]
    static extern bool InitializeProcThreadAttributeList(IntPtr list,int count,int flags,ref IntPtr size);
    [DllImport("kernel32",SetLastError=true)]
    static extern bool UpdateProcThreadAttribute(IntPtr list,uint flags,IntPtr attribute,IntPtr value,IntPtr size,IntPtr previous,IntPtr returned);
    [DllImport("kernel32")] static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("advapi32",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool LogonUserW(string user,string domain,IntPtr password,int type,int provider,out IntPtr token);
    [DllImport("advapi32",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool CreateProcessAsUserW(IntPtr token,string application,StringBuilder command,
        IntPtr processAttributes,IntPtr threadAttributes,bool inherit,uint flags,
        IntPtr environment,string directory,ref StartupEx startup,out ProcessInfo process);
    [DllImport("kernel32",SetLastError=true)] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32",SetLastError=true)] static extern uint WaitForSingleObject(IntPtr handle,uint ms);
    [DllImport("kernel32",SetLastError=true)] static extern bool GetExitCodeProcess(IntPtr handle,out uint code);
    [DllImport("kernel32",SetLastError=true)] static extern bool TerminateProcess(IntPtr handle,uint code);
    IntPtr pc, process;
    FileStream input, output;
    Task reader;
    readonly object gate=new object();
    readonly StringBuilder transcript=new StringBuilder();
    Exception readError;
    bool disposed;
    const int MaxChars=1048576;
    static void Check(bool ok,string step) {
        if(!ok) throw new Win32Exception(Marshal.GetLastWin32Error(),step);
    }
    static void Close(ref IntPtr handle) {
        if(handle!=IntPtr.Zero) { CloseHandle(handle); handle=IntPtr.Zero; }
    }
    // Fixed fixture arguments only, quoted with Windows CRT rules.
    static string Quote(string s) {
        var b=new StringBuilder("\""); int slashes=0;
        foreach(char ch in s) {
            if(ch=='\\') { slashes++; continue; }
            if(ch=='"') { b.Append('\\',slashes*2+1); b.Append(ch); }
            else { b.Append('\\',slashes); b.Append(ch); }
            slashes=0;
        }
        b.Append('\\',slashes*2); b.Append('"'); return b.ToString();
    }
    public ConsoleSession(string user,string domain,System.Security.SecureString password,
        string application,string[] arguments,string directory,string systemRoot) {
        IntPtr inRead=IntPtr.Zero,inWrite=IntPtr.Zero,outRead=IntPtr.Zero,outWrite=IntPtr.Zero;
        IntPtr token=IntPtr.Zero,attrs=IntPtr.Zero,env=IntPtr.Zero,secret=IntPtr.Zero;
        bool initialized=false;
        try {
            secret=Marshal.SecureStringToGlobalAllocUnicode(password);
            try { Check(LogonUserW(user,domain,secret,2,0,out token),"LogonUser"); }
            finally { Marshal.ZeroFreeGlobalAllocUnicode(secret); secret=IntPtr.Zero; }
            Check(CreatePipe(out inRead,out inWrite,IntPtr.Zero,0),"input pipe");
            Check(CreatePipe(out outRead,out outWrite,IntPtr.Zero,0),"output pipe");
            int hr=CreatePseudoConsole(new Coord{X=240,Y=80},inRead,outWrite,0,out pc);
            if(hr!=0) Marshal.ThrowExceptionForHR(hr);
            Close(ref inRead); Close(ref outWrite);
            input=new FileStream(new SafeFileHandle(inWrite,true),FileAccess.Write); inWrite=IntPtr.Zero;
            output=new FileStream(new SafeFileHandle(outRead,true),FileAccess.Read); outRead=IntPtr.Zero;
            // Drain output on a separate thread before creating the child.
            reader=Task.Run(()=>ReadOutput());
            IntPtr size=IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero,1,0,ref size);
            if(size==IntPtr.Zero) throw new InvalidOperationException("Attribute list size unavailable");
            attrs=Marshal.AllocHGlobal(size);
            Check(InitializeProcThreadAttributeList(attrs,1,0,ref size),"initialize attributes");
            initialized=true;
            Check(UpdateProcThreadAttribute(attrs,0,new IntPtr(0x00020016),pc,
                new IntPtr(IntPtr.Size),IntPtr.Zero,IntPtr.Zero),"attach pseudoconsole");
            var startup=new StartupEx();
            startup.startup.cb=Marshal.SizeOf<StartupEx>(); startup.attributes=attrs;
            var cmd=new StringBuilder(Quote(application));
            foreach(string arg in arguments) cmd.Append(' ').Append(Quote(arg));
            // No inherited CI secrets or Python configuration.
            env=Marshal.StringToHGlobalUni("PATH="+systemRoot+"\\System32\0SystemRoot="+systemRoot+
                "\0WINDIR="+systemRoot+"\0\0");
            ProcessInfo pi;
            Check(CreateProcessAsUserW(token,application,cmd,IntPtr.Zero,IntPtr.Zero,false,
                0x00080000|0x00000400,env,directory,ref startup,out pi),"CreateProcessAsUser");
            process=pi.process; CloseHandle(pi.thread);
        } catch { Dispose(); throw; }
        finally {
            if(initialized) DeleteProcThreadAttributeList(attrs);
            if(attrs!=IntPtr.Zero) Marshal.FreeHGlobal(attrs);
            if(env!=IntPtr.Zero) Marshal.FreeHGlobal(env);
            Close(ref token); Close(ref inRead); Close(ref inWrite); Close(ref outRead); Close(ref outWrite);
        }
    }
    void ReadOutput() {
        try {
            using(var sr=new StreamReader(output,new UTF8Encoding(false),false,4096,true)) {
                char[] b=new char[4096]; int n;
                while((n=sr.Read(b,0,b.Length))>0) {
                    lock(gate) {
                        if(transcript.Length+n>MaxChars) throw new InvalidDataException("Console output limit");
                        transcript.Append(b,0,n);
                    }
                }
            }
        } catch(Exception e) { lock(gate) readError=e; }
    }
    public string Transcript { get { lock(gate) return transcript.ToString(); } }
    public void WaitForText(string marker,int timeoutMs) {
        var clock=System.Diagnostics.Stopwatch.StartNew();
        while(clock.ElapsedMilliseconds<timeoutMs) {
            lock(gate) {
                if(readError!=null) throw new IOException("Console reader failed",readError);
                if(transcript.ToString().Contains(marker)) return;
            }
            if(WaitForSingleObject(process,0)==0) throw new InvalidOperationException("Child exited before marker");
            Thread.Sleep(20);
        }
        throw new TimeoutException("Console marker timeout");
    }
    public void Send(string value) {
        byte[] bytes=Encoding.UTF8.GetBytes(value);
        input.Write(bytes,0,bytes.Length); input.Flush();
    }
    public uint Finish(int timeoutMs) {
        if(WaitForSingleObject(process,(uint)timeoutMs)!=0) throw new TimeoutException("Console process timeout");
        uint code; Check(GetExitCodeProcess(process,out code),"exit code");
        input.Dispose(); input=null;
        if(pc!=IntPtr.Zero) { ClosePseudoConsole(pc); pc=IntPtr.Zero; }
        if(!reader.Wait(5000)) throw new TimeoutException("Console output drain timeout");
        lock(gate) if(readError!=null) throw new IOException("Console reader failed",readError);
        return code;
    }
    public void Dispose() {
        if(disposed) return; disposed=true;
        if(process!=IntPtr.Zero && WaitForSingleObject(process,0)==258) {
            TerminateProcess(process,1); WaitForSingleObject(process,5000);
        }
        if(input!=null) input.Dispose();
        if(pc!=IntPtr.Zero) { ClosePseudoConsole(pc); pc=IntPtr.Zero; }
        if(output!=null) output.Dispose();
        Close(ref process);
    }
}
}
