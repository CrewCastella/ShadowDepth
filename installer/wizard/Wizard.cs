// ShadowDepth のインストーラとアンインストーラの画面。ShadowDepth.nsi の exe が一時フォルダに取り出して起動する。
//
// 画面の担当はここで、ファイルの配置・登録・削除は NSIS のまま。--uninstall のときは、
// アンインストーラ自身を /S で実行して削除する。インストールは:
//   1. インストーラ自身を /S /FILESONLY で実行して、ファイルを置く
//   2. install.ps1 を実行して部品を入れ、その出力を画面に出す
//
// Windows に入っている .NET Framework の csc.exe で installer\build.ps1 が作る。C# 5 までの書き方にすること。
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Microsoft.Win32;

// これが無いと、画面の拡大率などが古い .NET の動きになる
[assembly: TargetFramework(".NETFramework,Version=v4.8")]
[assembly: AssemblyTitle("ShadowDepth セットアップ")]
[assembly: AssemblyProduct("ShadowDepth")]

namespace ShadowDepthSetup
{
    // 色は shadowdepth/static/index.html の :root と同じ。CSS の rgba() は #AARRGGBB にする
    static class Palette
    {
        static readonly string[,] Colors =
        {
            // 名前           ライト       ダーク
            { "Bg",           "#F5F4FA",   "#0F0E17" },
            { "BgElev",       "#FBFAFF",   "#15131F" },
            { "Surface",      "#FFFFFF",   "#1B1928" },
            { "Surface2",     "#EFEDF8",   "#232033" },
            { "Surface3",     "#E0DCF1",   "#322E49" },
            { "Field",        "#F9F8FD",   "#181624" },
            { "Ink",          "#1B1929",   "#EFEDF9" },
            { "InkSoft",      "#4A4661",   "#C4C0DA" },
            { "InkFaint",     "#6B6685",   "#928DAF" },
            { "Line",         "#1A342870", "#1ABEB2FF" },
            { "LineStrong",   "#2E342870", "#2EBEB2FF" },
            { "Primary",      "#6A45E6",   "#7C5CF5" },
            { "PrimaryHover", "#5A36D4",   "#8D71FA" },
            { "OnPrimary",    "#FFFFFF",   "#FFFFFF" },
            { "Accent",       "#5A38CF",   "#B9A8FF" },
            { "Brand",        "#7C5CF5",   "#9579FF" },
            { "BrandSoft",    "#2E7C5CF5", "#389579FF" },
            { "AccentWash",   "#147C5CF5", "#1A9579FF" },
            { "Error",        "#C23D52",   "#F2949F" },
            { "ErrorWash",    "#1AC23D52", "#1FF2949F" },
            { "Backdrop",     "#571C1638", "#9E06050C" },
        };

        public static Color Get(string name, bool dark)
        {
            for (int i = 0; i < Colors.GetLength(0); i++)
                if (Colors[i, 0] == name) return (Color)ColorConverter.ConvertFromString(Colors[i, dark ? 2 : 1]);
            throw new ArgumentException(name);
        }

        public static void Apply(FrameworkElement root, bool dark)
        {
            for (int i = 0; i < Colors.GetLength(0); i++)
            {
                var brush = new SolidColorBrush(Get(Colors[i, 0], dark));
                brush.Freeze();
                root.Resources[Colors[i, 0]] = brush;
            }
        }

        // 更新のときは、アプリで選んだ表示（ライト / ダーク）に合わせる。無ければ Windows の設定に合わせる
        public static bool IsDark(string installDir)
        {
            try
            {
                string settings = File.ReadAllText(Path.Combine(installDir, "cache", "settings.json"), Encoding.UTF8);
                Match m = Regex.Match(settings, "\"theme\"\\s*:\\s*\"(light|dark)\"");
                if (m.Success) return m.Groups[1].Value == "dark";
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            object light = Registry.GetValue(
                @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 1);
            return light is int && (int)light == 0;
        }
    }

    // install.ps1 と installer\setup.py が出す「==> …」の行と、そのときに画面に出す内容
    class Phase
    {
        public readonly string Marker, Label;
        public readonly int Percent;
        public Phase(string marker, string label, int percent) { Marker = marker; Label = label; Percent = percent; }

        // tests/test_installer.py が、setup.py の step() の文と合っているか確かめる
        public static readonly Phase[] All =
        {
            new Phase("Installing uv", "必要な道具 (uv) を入れています", 3),
            new Phase("Preparing Python", "Python を用意しています", 5),
            new Phase("GPU を調べています", "GPU を調べています", 10),
            new Phase("Python の環境を作ります", "Python の環境を作っています", 12),
            new Phase("PyTorch を入れます", "PyTorch を入れています（数 GB になることがあります）", 15),
            new Phase("残りのパッケージを入れます", "残りのパッケージを入れています", 52),
            new Phase("GPU で計算できるか確かめます", "GPU で計算できるか確かめています", 64),
            new Phase("PyTorch を確かめます", "PyTorch を確かめています", 64),
            new Phase("深度推定モデルを取得します", "深度推定モデルを取得しています", 68),
            new Phase("被写体選択モデルを取得します", "被写体選択モデルを取得しています", 82),
            new Phase("テスト推論をします", "テスト推論をしています", 91),
            new Phase("ショートカットを作ります", "ショートカットを作っています", 96),
            new Phase("完了しました", "仕上げています", 99),
        };
    }

    struct OutputLine
    {
        public string Text;
        public int Source;      // 0: 標準出力, 1: 標準エラー
        public bool Transient;  // \r で終わる行（ダウンロードの進み具合）。次の行で置き換える
    }

    // 子プロセスの出力を読んで、行に分けてためる
    static class Output
    {
        static readonly Regex Ansi = new Regex("\u001B\\[[0-9;?]*[A-Za-z]");

        public static Thread Read(Stream stream, int source, ConcurrentQueue<OutputLine> queue)
        {
            var thread = new Thread(() =>
            {
                var reader = new StreamReader(stream, new UTF8Encoding(false));
                var line = new StringBuilder();
                var chunk = new char[1024];
                bool carriageReturn = false;
                try
                {
                    int count;
                    while ((count = reader.Read(chunk, 0, chunk.Length)) > 0)
                    {
                        for (int i = 0; i < count; i++)
                        {
                            char c = chunk[i];
                            if (carriageReturn && c != '\n') Push(queue, line, source, true);
                            carriageReturn = c == '\r';
                            if (c == '\n') Push(queue, line, source, false);
                            else if (c != '\r' && c != '﻿') line.Append(c);
                        }
                    }
                }
                catch (IOException) { }
                catch (ObjectDisposedException) { }
                if (line.Length > 0) Push(queue, line, source, false);
            });
            thread.IsBackground = true;
            thread.Start();
            return thread;
        }

        static void Push(ConcurrentQueue<OutputLine> queue, StringBuilder line, int source, bool transient)
        {
            string text = Ansi.Replace(line.ToString(), "");
            line.Length = 0;
            if (transient && text.Trim().Length == 0) return;
            queue.Enqueue(new OutputLine { Text = text, Source = source, Transient = transient });
        }
    }

    class Failure : Exception
    {
        public readonly string Title;
        public Failure(string title, string message) : base(message) { Title = title; }
    }

    // 画面 1 枚分。左の手順の名前と、上のバーと下のボタンに出す文
    class Page
    {
        public readonly string Element, Step, Title, Sub, Next;
        public Page(string element, string step, string title, string sub, string next)
        {
            Element = element; Step = step; Title = title; Sub = sub; Next = next;
        }
    }

    class Wizard
    {
        const string AppMutex = "ShadowDepthAppMutex";  // app.py と ShadowDepth.nsi と同じ名前
        const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ShadowDepth";
        const int MaxLogLines = 1500;

        // NSIS の終了コードに合わせる
        const int ExitOk = 0, ExitCancelled = 1, ExitFailed = 2;

        readonly string setupExe = Environment.GetEnvironmentVariable("SD_SETUP_EXE");
        readonly string installDir = Environment.GetEnvironmentVariable("SD_SETUP_DIR");
        readonly string version = Environment.GetEnvironmentVariable("SD_SETUP_VERSION") ?? "";
        readonly bool uninstall, upgrade, dark;
        readonly Page[] flow;
        readonly int workPage, donePage;  // インストールや削除をする画面と、最後の画面

        readonly Window window;
        readonly ConcurrentQueue<OutputLine> output = new ConcurrentQueue<OutputLine>();
        readonly List<string> log = new List<string>();
        int transientSource = -1;  // ログの最後の行が置き換え対象なら、その出力元
        string failureReason;      // setup.py の「[失敗]」に続く説明
        bool collectingFailure;

        int page;
        bool working, failed;
        volatile bool cancelRequested;
        volatile Process child;
        int exitCode = ExitCancelled;

        public Wizard(bool uninstall, bool desktop)
        {
            this.uninstall = uninstall;
            upgrade = File.Exists(Path.Combine(installDir, ".shadowdepth-install"));
            dark = Palette.IsDark(installDir);  // アンインストールで設定が消える前に読む
            flow = uninstall ? UninstallFlow() : InstallFlow();
            donePage = flow.Length - 1;
            workPage = donePage - 1;

            using (Stream xaml = Resource("Wizard.xaml")) window = (Window)XamlReader.Load(xaml);
            Palette.Apply(window, dark);
            using (Stream icon = Resource("shadowdepth.ico"))
                window.Icon = BitmapFrame.Create(icon, BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
            using (var reader = new StreamReader(Resource("LICENSE"), Encoding.UTF8))
                Find<TextBox>("LicenseText").Text = reader.ReadToEnd();

            Find<TextBlock>("VersionText").Text = version.Length > 0 ? "バージョン " + version : "";
            Find<TextBlock>("DirText").Text = installDir;
            Find<TextBlock>("DirNote").Text = upgrade
                ? "インストール済みの ShadowDepth を更新します。設定は残ります。"
                : "このユーザー専用のフォルダに入れます。";
            Find<CheckBox>("DesktopCheck").IsChecked = desktop;
            if (uninstall) PrepareUninstallTexts();

            Click("NextButton", OnNext);
            Click("BackButton", () => Show(failed ? workPage - 1 : page - 1));
            Click("CancelButton", () => window.Close());
            Click("LogButton", OpenLog);
            Click("KeepButton", () => ShowConfirm(false));
            Click("StopButton", StopInstall);

            window.SourceInitialized += (s, e) => PaintTitleBar();
            window.ContentRendered += (s, e) => window.Activate();
            window.Closing += (s, e) =>
            {
                if (!working) return;
                e.Cancel = true;
                if (!uninstall) ShowConfirm(true);  // 削除は途中で止めない
            };
            window.PreviewKeyDown += (s, e) =>
            {
                if (e.Key != System.Windows.Input.Key.Escape) return;
                e.Handled = true;
                if (Find<Grid>("Confirm").IsVisible) ShowConfirm(false);
                else window.Close();
            };

            var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(100) };
            timer.Tick += (s, e) => DrainOutput();
            timer.Start();

            AnimatePulse();
            Show(0);
        }

        public int Run()
        {
            new Application().Run(window);
            return exitCode;
        }

        // ---------- 画面の流れ ----------
        Page[] InstallFlow()
        {
            return new[]
            {
                new Page("PageWelcome", "ようこそ", upgrade ? "ShadowDepth を更新します" : "ShadowDepth をインストールします",
                         "写真にあとからピントを合わせる、レフォーカスとレタッチのアプリです。", "次へ"),
                new Page("PageLicense", "ライセンス", "ライセンス", "内容を確認して、同意する場合は次へ進んでください。", "同意して次へ"),
                new Page("PageOptions", "設定", "インストールの設定", "ショートカットとインストール先を確認してください。",
                         upgrade ? "更新する" : "インストール"),
                new Page("PageInstall", "インストール", upgrade ? "更新しています" : "インストールしています",
                         "終わるまで、このウィンドウは閉じないでください。", ""),
                new Page("PageDone", "完了", "完了", "準備ができました。", "完了"),
            };
        }

        static Page[] UninstallFlow()
        {
            return new[]
            {
                new Page("PageRemove", "確認", "ShadowDepth をアンインストールします", "消えるものと残るものを確認してください。", "アンインストール"),
                new Page("PageInstall", "削除", "アンインストールしています", "終わるまで、お待ちください。", ""),
                new Page("PageDone", "完了", "完了", "削除が終わりました。", "閉じる"),
            };
        }

        void PrepareUninstallTexts()
        {
            window.Title = "ShadowDepth アンインストール";
            Find<TextBlock>("StepHead").Text = "アンインストール";
            Find<TextBlock>("RemoveDir").Text = installDir;
            Find<TextBlock>("ProgressNote").Text = "ファイルの数が多いので、少し時間がかかることがあります。";
            Find<TextBlock>("DoneTitle").Text = "アンインストールが完了しました";
            Find<TextBlock>("DoneText").Text = "元の写真と、書き出した画像は残っています。";
            // 削除には記録も進み具合の割合も無いので、動いていることだけを出す
            foreach (string name in new[] { "LogHead", "LogCard", "Progress", "PercentText", "LaunchCheck" })
                SetVisible(Find<FrameworkElement>(name), false);
        }

        // ---------- 画面 ----------
        T Find<T>(string name) where T : class { return (T)window.FindName(name); }

        void Click(string name, Action action) { Find<Button>(name).Click += (s, e) => action(); }

        static Stream Resource(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

        static void SetVisible(UIElement element, bool visible)
        {
            element.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        }

        void Show(int next)
        {
            page = next;
            failed = false;
            Page current = flow[page];
            foreach (string name in new[] { "PageWelcome", "PageLicense", "PageOptions", "PageRemove", "PageInstall", "PageDone" })
                SetVisible(Find<FrameworkElement>(name), name == current.Element);
            Find<TextBlock>("PageTitle").Text = current.Title;
            Find<TextBlock>("PageSub").Text = current.Sub;

            var nextButton = Find<Button>("NextButton");
            var cancelButton = Find<Button>("CancelButton");
            nextButton.Content = current.Next;
            // 取り消せない削除は、Enter を押しただけでは始めない
            bool confirmRemoval = uninstall && page == 0;
            nextButton.IsDefault = !confirmRemoval;
            SetVisible(nextButton, page != workPage);
            SetVisible(Find<Button>("BackButton"), page > 0 && page < workPage);
            SetVisible(cancelButton, page != donePage && !(uninstall && page == workPage));
            cancelButton.Content = page == workPage ? "中止" : "キャンセル";
            SetVisible(Find<Button>("LogButton"), false);
            BuildStepList();
            if (confirmRemoval) cancelButton.Focus();
            else if (page != workPage) nextButton.Focus();
        }

        void BuildStepList()
        {
            var list = Find<StackPanel>("StepList");
            list.Children.Clear();
            for (int i = 0; i < flow.Length; i++)
            {
                bool current = i == page, finished = i < page || page == donePage;
                var mark = new Border { Width = 18, Height = 18, CornerRadius = new CornerRadius(4), Margin = new Thickness(0, 0, 10, 0) };
                var markText = new TextBlock
                {
                    Text = finished ? "✓" : (i + 1).ToString(),
                    FontSize = 10, FontWeight = FontWeights.SemiBold,
                    HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
                };
                mark.SetResourceReference(Border.BackgroundProperty, current || finished ? "BrandSoft" : "Surface2");
                markText.SetResourceReference(TextBlock.ForegroundProperty, current || finished ? "Accent" : "InkFaint");
                mark.Child = markText;

                var label = new TextBlock { Text = flow[i].Step, VerticalAlignment = VerticalAlignment.Center };
                label.FontWeight = current ? FontWeights.SemiBold : FontWeights.Normal;
                label.SetResourceReference(TextBlock.ForegroundProperty, current ? "Ink" : finished ? "InkSoft" : "InkFaint");

                var row = new StackPanel { Orientation = Orientation.Horizontal };
                row.Children.Add(mark);
                row.Children.Add(label);
                var item = new Border { CornerRadius = new CornerRadius(6), Padding = new Thickness(12, 8, 8, 8), Margin = new Thickness(0, 0, 0, 2), Child = row };
                if (current) item.SetResourceReference(Border.BackgroundProperty, "BrandSoft");
                list.Children.Add(item);
            }
        }

        // アプリの読み込み中と同じ、順に跳ねる 3 つの点
        void AnimatePulse()
        {
            if (!SystemParameters.ClientAreaAnimation) return;
            var dots = Find<StackPanel>("Pulse").Children;
            for (int i = 0; i < dots.Count; i++)
            {
                var animation = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromSeconds(1.4), RepeatBehavior = RepeatBehavior.Forever };
                animation.KeyFrames.Add(new LinearDoubleKeyFrame(0.25, KeyTime.FromPercent(0)));
                animation.KeyFrames.Add(new LinearDoubleKeyFrame(1, KeyTime.FromPercent(0.35)));
                animation.KeyFrames.Add(new LinearDoubleKeyFrame(0.25, KeyTime.FromPercent(0.7)));
                animation.BeginTime = TimeSpan.FromSeconds(0.18 * i);
                dots[i].Opacity = 0.25;
                dots[i].BeginAnimation(UIElement.OpacityProperty, animation);
            }
        }

        [DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

        // タイトルバーも画面の色にする（色の指定は Windows 11 だけ。古い Windows では何も起きない）
        void PaintTitleBar()
        {
            IntPtr handle = new WindowInteropHelper(window).Handle;
            int useDark = dark ? 1 : 0;
            DwmSetWindowAttribute(handle, 20, ref useDark, 4);  // DWMWA_USE_IMMERSIVE_DARK_MODE
            Color c = Palette.Get("BgElev", dark);
            int caption = c.R | (c.G << 8) | (c.B << 16);
            DwmSetWindowAttribute(handle, 35, ref caption, 4);  // DWMWA_CAPTION_COLOR
        }

        void OnNext()
        {
            if (Find<Grid>("Confirm").IsVisible) return;
            if (failed || page == workPage - 1) StartWork();
            else if (page == donePage) Finish();
            else Show(page + 1);
        }

        void ShowConfirm(bool visible)
        {
            Find<TextBlock>("ConfirmText").Text =
                "ここまでに入れたファイルは残ります。もう一度このインストーラを実行すると、続きから入れ直せます。";
            SetVisible(Find<Grid>("Confirm"), visible);
            Find<Grid>("Shell").IsEnabled = !visible;
            if (visible) Find<Button>("KeepButton").Focus();
        }

        // ---------- インストールとアンインストール ----------
        void StartWork()
        {
            if (IsAppRunning())
            {
                Show(workPage);
                ShowFailure("ShadowDepth が起動中です", "ShadowDepth を終了してから「再試行」を押してください。", false);
                return;
            }
            Show(workPage);
            working = true;
            cancelRequested = false;
            exitCode = ExitCancelled;
            log.Clear();
            transientSource = -1;
            failureReason = null;
            collectingFailure = false;
            Find<TextBox>("LogText").Clear();
            SetVisible(Find<FrameworkElement>("ProgressCard"), true);
            SetVisible(Find<FrameworkElement>("ErrorCard"), false);
            SetStep(uninstall ? "ファイルを削除しています" : "アプリのファイルを置いています", 1);

            bool desktop = Find<CheckBox>("DesktopCheck").IsChecked == true;
            var worker = new Thread(() =>
            {
                Failure failure = null;
                try
                {
                    if (uninstall) RemoveAll();
                    else InstallAll(desktop);
                }
                catch (Failure e) { failure = e; }
                catch (Exception e) { failure = new Failure(uninstall ? "アンインストールに失敗しました" : "インストールに失敗しました", e.Message); }
                window.Dispatcher.BeginInvoke(new Action(() => OnWorkEnded(failure)));
            });
            worker.IsBackground = true;
            worker.Start();
        }

        // 別スレッドで動く。画面には触らない
        void RemoveAll()
        {
            // setupExe は、NSIS が一時フォルダに複製したアンインストーラ。_?= を付けると
            // 複製を作り直さないので、終わるまで待てる（_?= は引用符なしで最後に置く決まり）
            var start = new ProcessStartInfo(setupExe, "/S _?=" + installDir);
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.GetTempPath();  // インストール先にいると、フォルダが消せない
            using (Process p = Process.Start(start))
            {
                p.WaitForExit();
                if (p.ExitCode != 0) throw NsisFailure(p.ExitCode);
            }
        }

        // 別スレッドで動く。画面には触らない
        void InstallAll(bool desktop)
        {
            // 1. ファイルの配置とアンインストーラの登録（NSIS の /D= は引用符なしで最後に置く決まり）
            var files = new ProcessStartInfo(setupExe, "/S /FILESONLY " + (desktop ? "" : "/NODESKTOP ") + "/D=" + installDir);
            files.UseShellExecute = false;
            using (Process p = Process.Start(files))
            {
                p.WaitForExit();
                if (p.ExitCode != 0) throw NsisFailure(p.ExitCode);
            }
            if (cancelRequested) return;

            // 2. 部品の導入。パスは環境変数で渡し、コマンドの文字列には入れない
            var start = new ProcessStartInfo(
                Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                "-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command \""
                + "[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false; "
                + "& $env:SD_INSTALL_SCRIPT" + (desktop ? "" : " -NoDesktop") + "; exit $LASTEXITCODE\"");
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardOutput = true;
            start.RedirectStandardError = true;
            start.WorkingDirectory = installDir;
            start.EnvironmentVariables["SD_INSTALL_SCRIPT"] = Path.Combine(installDir, "install.ps1");
            start.EnvironmentVariables["PYTHONUTF8"] = "1";
            start.EnvironmentVariables["NO_COLOR"] = "1";

            using (Process p = Process.Start(start))
            {
                child = p;
                if (cancelRequested) KillTree(p);
                Thread stdout = Output.Read(p.StandardOutput.BaseStream, 0, output);
                Thread stderr = Output.Read(p.StandardError.BaseStream, 1, output);
                p.WaitForExit();
                // 残ったプロセスが出力を握っていても、いつまでも待たない
                stdout.Join(3000);
                stderr.Join(3000);
                child = null;
                if (p.ExitCode != 0)
                    throw new Failure("必要な部品の導入に失敗しました", null);
            }

            WriteEstimatedSize();
        }

        Failure NsisFailure(int code)
        {
            if (code == 3) return new Failure("ShadowDepth が起動中です", "ShadowDepth を終了してから「再試行」を押してください。");
            if (code == 4) return new Failure("インストールできません", installDir + " は空ではないため、インストールできません。");
            if (code == 5) return new Failure("保存先を確認してください",
                "ShadowDepth の管理フォルダに書き出した画像がある場合は移動し、アプリで別の保存先を選んでからやり直してください。");
            return new Failure(uninstall ? "削除できませんでした" : "ファイルを配置できませんでした", "終了コード " + code);
        }

        static bool IsAppRunning()
        {
            Mutex mutex;
            try
            {
                if (!Mutex.TryOpenExisting(AppMutex, System.Security.AccessControl.MutexRights.Synchronize, out mutex)) return false;
            }
            catch (UnauthorizedAccessException) { return true; }
            mutex.Dispose();
            return true;
        }

        // 「インストールされているアプリ」に出る大きさ。失敗しても困らないので、エラーは無視する
        void WriteEstimatedSize()
        {
            try
            {
                long bytes = 0;
                foreach (FileInfo file in new DirectoryInfo(installDir).EnumerateFiles("*", SearchOption.AllDirectories))
                    bytes += file.Length;
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallKey, true))
                    if (key != null) key.SetValue("EstimatedSize", (int)Math.Min(bytes / 1024, int.MaxValue), RegistryValueKind.DWord);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        void StopInstall()
        {
            ShowConfirm(false);
            if (!working) return;
            cancelRequested = true;
            SetStep("中止しています…", (int)Find<ProgressBar>("Progress").Value);
            Find<Button>("CancelButton").IsEnabled = false;
            Process p = child;
            if (p != null) KillTree(p);
        }

        static void KillTree(Process p)
        {
            try
            {
                var kill = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "taskkill.exe"), "/T /F /PID " + p.Id);
                kill.UseShellExecute = false;
                kill.CreateNoWindow = true;
                using (Process k = Process.Start(kill)) k.WaitForExit(10000);
            }
            catch (InvalidOperationException) { }  // もう終わっている
        }

        void OnWorkEnded(Failure failure)
        {
            DrainOutput();
            working = false;
            Find<Button>("CancelButton").IsEnabled = true;
            if (cancelRequested)
            {
                window.Close();
                return;
            }
            ShowConfirm(false);
            if (failure == null)
            {
                exitCode = ExitOk;
                Show(donePage);
                if (uninstall)
                {
                    ShowLeftovers();
                    return;
                }
                // 「WebView2 が無い」の注意は、記録を見なくても分かるようにする
                if (log.Exists(l => l.Contains("WebView2 ランタイムが見つかりません")))
                {
                    ShowDoneNote("画面の表示に必要な WebView2 ランタイムが見つかりません。次から入れてください:\n"
                                 + "https://developer.microsoft.com/microsoft-edge/webview2/");
                }
                return;
            }

            exitCode = ExitFailed;
            string message = failure.Message;
            bool setupFailed = failure.Title == "必要な部品の導入に失敗しました";
            if (setupFailed)
                message = (failureReason != null ? failureReason + "\n\n" : "")
                          + "通信やグラフィックドライバを確認して「再試行」を押してください。"
                          + "あとでやり直す場合は、スタートメニューの「ShadowDepth の再セットアップ」を実行してください。";
            ShowFailure(failure.Title, message, File.Exists(LogPath()));
        }

        void ShowDoneNote(string text)
        {
            var note = Find<TextBlock>("DoneNote");
            note.Text = text;
            SetVisible(note, true);
        }

        // NSIS は、使用中などで消せないファイルがあっても成功で終わるので、残ったものを知らせる
        void ShowLeftovers()
        {
            if (!Directory.Exists(installDir)) return;
            foreach (string name in new[] { ".venv", "cache", "shadowdepth", "installer", "Uninstall.exe" })
            {
                string path = Path.Combine(installDir, name);
                if (!Directory.Exists(path) && !File.Exists(path)) continue;
                ShowDoneNote("使用中などで削除できなかったファイルがあります。PC を再起動してから、次のフォルダを確認してください:\n" + installDir);
                return;
            }
            ShowDoneNote("自分で追加したファイルなどは、次のフォルダに残しています:\n" + installDir);
        }

        void ShowFailure(string title, string message, bool hasLog)
        {
            failed = true;
            exitCode = ExitFailed;
            Find<TextBlock>("PageTitle").Text = uninstall ? "アンインストールできませんでした" : "インストールできませんでした";
            Find<TextBlock>("PageSub").Text = "下の内容を確認してください。";
            Find<TextBlock>("ErrorTitle").Text = title;
            Find<TextBlock>("ErrorText").Text = message;
            SetVisible(Find<FrameworkElement>("ProgressCard"), false);
            SetVisible(Find<FrameworkElement>("ErrorCard"), true);
            var next = Find<Button>("NextButton");
            next.Content = "再試行";
            next.IsDefault = true;
            SetVisible(next, true);
            SetVisible(Find<Button>("BackButton"), true);
            Find<Button>("CancelButton").Content = "閉じる";
            SetVisible(Find<Button>("CancelButton"), true);
            SetVisible(Find<Button>("LogButton"), hasLog);
            next.Focus();
        }

        void SetStep(string label, int percent)
        {
            Find<TextBlock>("StepText").Text = label;
            Find<ProgressBar>("Progress").Value = percent;
            Find<TextBlock>("PercentText").Text = percent + " %";
        }

        void DrainOutput()
        {
            OutputLine line;
            bool changed = false;
            while (output.TryDequeue(out line))
            {
                changed = true;
                if (transientSource == line.Source && log.Count > 0) log[log.Count - 1] = line.Text;
                else log.Add(line.Text);
                transientSource = line.Transient ? line.Source : -1;
                if (!line.Transient) ReadMarkers(line.Text);
            }
            if (!changed) return;
            if (log.Count > MaxLogLines) log.RemoveRange(0, log.Count - MaxLogLines);
            var box = Find<TextBox>("LogText");
            box.Text = string.Join("\n", log);
            box.ScrollToEnd();
        }

        void ReadMarkers(string text)
        {
            if (collectingFailure)
            {
                // setup.py の fail() は「[失敗] 理由」の後に「記録: …」を出して終わる
                if (text.StartsWith("記録:") || text.StartsWith("Installation failed")) collectingFailure = false;
                else if (text.Trim().Length > 0) failureReason += "\n" + text;
                return;
            }
            if (text.StartsWith("[失敗] "))
            {
                failureReason = text.Substring("[失敗] ".Length);
                collectingFailure = true;
                return;
            }
            if (!text.StartsWith("==> ") || cancelRequested) return;
            string marker = text.Substring(4);
            foreach (Phase phase in Phase.All)
            {
                if (!marker.StartsWith(phase.Marker)) continue;
                SetStep(phase.Label, phase.Percent);
                return;
            }
        }

        string LogPath() { return Path.Combine(installDir, "cache", "setup.log"); }

        void OpenLog()
        {
            // .log の関連付けが無い PC もあるので、メモ帳で開く
            Process.Start(Path.Combine(Environment.SystemDirectory, "notepad.exe"), "\"" + LogPath() + "\"");
        }

        void Finish()
        {
            string link = Path.Combine(installDir, "ShadowDepth.lnk");
            if (!uninstall && Find<CheckBox>("LaunchCheck").IsChecked == true && File.Exists(link))
                Process.Start(new ProcessStartInfo(link) { UseShellExecute = true });
            window.Close();
        }
    }

    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            try
            {
                if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("SD_SETUP_EXE"))
                    || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("SD_SETUP_DIR")))
                {
                    MessageBox.Show("ShadowDepth-Setup の exe から起動してください。", "ShadowDepth セットアップ");
                    return 2;
                }
                bool first;
                using (new Mutex(true, "ShadowDepthSetupMutex", out first))
                {
                    if (!first)
                    {
                        MessageBox.Show("ShadowDepth のインストーラかアンインストーラが、すでに起動しています。", "ShadowDepth セットアップ");
                        return 1;
                    }
                    return new Wizard(Array.IndexOf(args, "--uninstall") >= 0, Array.IndexOf(args, "--no-desktop") < 0).Run();
                }
            }
            catch (Exception e)
            {
                MessageBox.Show("インストーラの画面を表示できませんでした。\n\n" + e, "ShadowDepth セットアップ");
                return 2;
            }
        }
    }
}
