// Invented programs to try the probe on. One file, compiled once and copied under several names:
// the name says which window to open (demo-winforms.exe, demo-wpf.exe...). They all look alike, in the same places,
// so that one list of points to click works for all. Written for the compiler that comes with Windows (C# 5).
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Threading;
using WF = System.Windows.Forms;
using W = System.Windows;
using C = System.Windows.Controls;

[assembly: System.Reflection.AssemblyTitle("Demo orders")]
[assembly: System.Windows.Media.DisableDpiAwareness]  // or WPF decides for all of them, even the one that must not know

static class Demo
{
    static readonly string[] Labels = { "Order number", "Item", "Quantity", "Unit price", "Delivery date", "Notes" };
    static readonly string[] Ids = { "txtOrder", "txtItem", "txtQuantity", "txtPrice", "txtDelivery", "txtNotes" };
    static readonly string[] Buttons = { "New order", "Save order", "Print order", "Check stock", "Add line", "Close order" };
    static readonly string[] Rows = { "Juniper Example, 12 lamps", "Maple Example, 3 chairs", "Birch Example, 1 desk" };
    const string Content = "Juniper Example";   // what a report must never hold
    const string Title = "Order 1001 - Juniper Example";
    const int Width = 580, Height = 440;

    static Rectangle Field(int i) { return new Rectangle(150, 20 + 40 * i, 200, 24); }
    static Rectangle Button(int i) { return new Rectangle(400, 20 + 40 * i, 150, 28); }
    static readonly Rectangle Check = new Rectangle(150, 262, 200, 24);
    static readonly Rectangle List = new Rectangle(20, 300, 530, 110);

    [STAThread]
    static void Main(string[] args)
    {
        string exe = System.IO.Path.GetFileNameWithoutExtension(System.Reflection.Assembly.GetExecutingAssembly().Location);
        string kind = exe.Substring(exe.IndexOf('-') + 1);
        if (kind != "old") SetProcessDPIAware();
        if (kind == "wpf" || kind == "combos") { new W.Application().Run(Wpf(kind == "combos")); return; }
        if (kind == "wpfmenus") { new W.Application().Run(WpfMenus()); return; }
        if (kind == "win32") { Win32(); return; }
        WF.Application.EnableVisualStyles();
        slow = kind == "slowstart";
        WF.Form form = kind == "winforms" || kind == "mixed" || slow ? Forms() : kind == "frozen" ? Frozen() : kind == "menus" ? Menus()
            : kind == "words" ? Words() : kind == "dialogs" ? Dialogs() : kind == "content" ? Contents() : kind == "old" ? Old() : Drawn(kind);
        if (kind == "mixed") { WF.Form second = Drawn("drawn"); second.Left = 40; second.Top = 300; second.Text = "Summary - Juniper Example"; second.Show(form); }
        WF.Application.Run(form);
    }

    static bool slow;

    // Takes 4 seconds for the first question about its controls, as large programs do
    class SlowForm : WF.Form
    {
        bool asked;
        protected override void WndProc(ref WF.Message m)
        {
            if (m.Msg == 0x3D && !asked) { asked = true; Thread.Sleep(4000); }
            base.WndProc(ref m);
        }
    }

    static WF.Form Form(string name)
    {
        WF.Form form = slow ? new SlowForm() : new WF.Form();
        form.AutoScaleMode = WF.AutoScaleMode.None;
        form.Name = name; form.Text = Title;
        form.StartPosition = WF.FormStartPosition.Manual;
        form.Location = new Point(20, 20);
        form.ClientSize = new Size(Width, Height);
        return form;
    }

    // Windows Forms, with real controls
    static WF.Form Forms()
    {
        WF.Form form = Form("frmOrder");
        for (int i = 0; i < Labels.Length; i++)
        {
            WF.Label label = new WF.Label();
            label.Text = Labels[i]; label.Bounds = new Rectangle(20, 24 + 40 * i, 120, 20); label.Name = "lbl" + i;
            WF.TextBox box = new WF.TextBox();
            box.Text = Content; box.Name = Ids[i]; box.Bounds = Field(i);
            WF.Button button = new WF.Button();
            button.Text = Buttons[i]; button.Name = "btn" + i; button.Bounds = Button(i);
            form.Controls.Add(label); form.Controls.Add(box); form.Controls.Add(button);
        }
        WF.CheckBox check = new WF.CheckBox(); check.Text = "Gift wrap"; check.Name = "chkGift"; check.Bounds = Check;
        WF.DataGridView grid = new WF.DataGridView();
        grid.Name = "gridLines"; grid.Bounds = List; grid.Columns.Add("client", "Client"); grid.Columns.Add("line", "Line");
        grid.Columns[0].Width = 250; grid.AllowUserToAddRows = false;
        foreach (string row in Rows) grid.Rows.Add(row, "lamp");
        form.Controls.Add(check); form.Controls.Add(grid);
        return form;
    }

    // A menu, and a list that drops down: both open in small windows without a title
    static WF.Form Menus()
    {
        WF.Form form = Form("frmMenus");
        WF.MenuStrip menu = new WF.MenuStrip();
        WF.ToolStripMenuItem orders = new WF.ToolStripMenuItem("Orders");
        orders.DropDownItems.Add("Duplicate order"); orders.DropDownItems.Add("Archive order");
        menu.Items.Add(orders);
        WF.Label label = new WF.Label(); label.Text = "Customer"; label.Bounds = new Rectangle(20, 84, 120, 20);
        WF.ComboBox combo = new WF.ComboBox();
        combo.Name = "cmbCustomer"; combo.DropDownStyle = WF.ComboBoxStyle.DropDownList; combo.Bounds = new Rectangle(150, 80, 200, 24);
        foreach (string row in Rows) combo.Items.Add(row);
        combo.SelectedIndex = 0;
        form.Controls.Add(label); form.Controls.Add(combo); form.Controls.Add(menu); form.MainMenuStrip = menu;
        return form;
    }

    // Menus and buttons whose labels are also words for a type of control
    static WF.Form Words()
    {
        WF.Form form = Form("frmWords");
        WF.MainMenu menu = new WF.MainMenu();
        foreach (string text in new string[] { "File", "Edit", "View" }) menu.MenuItems.Add(text).MenuItems.Add("Copy line");
        form.Menu = menu;
        string[] words = { "Edit", "Calendar", "Image", "List", "Menu", "Table" };
        for (int i = 0; i < words.Length; i++) { WF.Button button = new WF.Button(); button.Text = words[i]; button.Bounds = Button(i); form.Controls.Add(button); }
        return form;
    }

    // A button that opens a window, whose own button closes it
    static WF.Form Dialogs()
    {
        WF.Form form = Form("frmMain");
        WF.Button open = new WF.Button(); open.Text = "Open options"; open.Name = "btnOpen"; open.Bounds = Button(0);
        WF.Panel panel = new WF.Panel(); panel.Name = "background"; panel.Bounds = new Rectangle(0, 60, Width, Height - 60);
        open.Click += delegate
        {
            WF.Form options = Form("frmOptions"); options.Text = "Options"; options.Location = new Point(60, 120); options.ClientSize = new Size(300, 200);
            WF.Button close = new WF.Button(); close.Text = "Apply"; close.Name = "btnApply"; close.Bounds = new Rectangle(50, 100, 150, 28);
            close.DialogResult = WF.DialogResult.OK; options.Controls.Add(close); options.ShowDialog(form);
        };
        form.Controls.Add(open); form.Controls.Add(panel);
        return form;
    }

    // What must not be kept: fields named after what they hold, and boxes to tick named after clients
    static WF.Form Contents()
    {
        WF.Form form = Form("frmPrint");
        WF.TextBox box = new WF.TextBox(); box.Text = Content; box.AccessibleName = Content; box.Bounds = Field(0);
        WF.TextBox item = new WF.TextBox(); item.Text = Content; item.AccessibleName = "Item"; item.Bounds = Field(1);
        WF.ComboBox combo = new WF.ComboBox(); combo.DropDownStyle = WF.ComboBoxStyle.DropDownList; combo.Bounds = Field(2); combo.AccessibleName = Rows[1];
        foreach (string row in Rows) combo.Items.Add(row);
        combo.SelectedIndex = 1;
        WF.CheckedListBox list = new WF.CheckedListBox(); list.Name = "lstPrint"; list.Bounds = List; list.CheckOnClick = true;
        foreach (string row in Rows) list.Items.Add(row);
        form.Controls.Add(box); form.Controls.Add(item); form.Controls.Add(combo); form.Controls.Add(list);
        return form;
    }

    // Does not know that screens can be scaled: Windows enlarges it. Its fields are shown as panels, as some toolkits do
    static WF.Form Old()
    {
        WF.Form form = Form("frmOld");
        for (int i = 0; i < Ids.Length; i++) { WF.Panel panel = new WF.Panel(); panel.Name = Ids[i]; panel.BackColor = Color.White; panel.Bounds = new Rectangle(20, 20 + 40 * i, 420, 24); form.Controls.Add(panel); }
        return form;
    }

    // Everything painted by the program itself. "drawn": on the window. "panel": on a named panel that covers it.
    // "search": on one that never has the keyboard, beside a real field. "inplace": with one real field, moved to the line in use.
    static WF.Form Drawn(string kind)
    {
        WF.Form form = Form(kind == "drawn" ? "" : "frmReturn");
        WF.Control canvas = form;
        if (kind != "drawn") { canvas = kind == "search" ? new WF.Panel() : (WF.Control)new WF.UserControl(); canvas.Name = "formView"; canvas.Dock = WF.DockStyle.Fill; form.Controls.Add(canvas); }
        if (kind == "search" || kind == "inplace")
        {
            WF.TextBox box = new WF.TextBox(); box.Name = kind == "search" ? "txtSearch" : "txtEditor"; box.Bounds = Field(0); canvas.Controls.Add(box);
            if (kind == "inplace")
            {
                int line = 0;
                Action<int> go = delegate(int to) { line = to % 6; box.Bounds = Field(line); box.Focus(); };
                canvas.MouseDown += delegate(object sender, WF.MouseEventArgs e) { if (e.X < 360 && e.Y < 240) go(e.Y / 40); };
                box.PreviewKeyDown += delegate(object sender, WF.PreviewKeyDownEventArgs e) { if (e.KeyCode == WF.Keys.Tab) e.IsInputKey = true; };
                box.KeyDown += delegate(object sender, WF.KeyEventArgs e) { if (e.KeyCode == WF.Keys.Tab) { e.SuppressKeyPress = true; go(line + 1); } };
            }
        }
        canvas.Paint += delegate(object sender, WF.PaintEventArgs e)
        {
            for (int i = 0; i < Labels.Length; i++)
            {
                e.Graphics.DrawString(Labels[i], canvas.Font, Brushes.Black, 20, 24 + 40 * i);
                e.Graphics.FillRectangle(Brushes.White, Field(i)); e.Graphics.DrawRectangle(Pens.Gray, Field(i));
                e.Graphics.DrawString(Content, canvas.Font, Brushes.Black, 154, 24 + 40 * i);
                e.Graphics.FillRectangle(Brushes.LightGray, Button(i)); e.Graphics.DrawRectangle(Pens.Gray, Button(i));
                e.Graphics.DrawString(Buttons[i], canvas.Font, Brushes.Black, 440, 26 + 40 * i);
            }
            e.Graphics.DrawRectangle(Pens.Gray, List);
        };
        return form;
    }

    // Stops answering for 6 seconds when its first button is clicked
    static WF.Form Frozen()
    {
        WF.Form form = Forms();
        foreach (WF.Control control in form.Controls)
            if (control.Name == "btn0") control.Click += delegate { Thread.Sleep(6000); };
        return form;
    }

    static W.Window Wpf(bool combos)
    {
        C.Canvas canvas = new C.Canvas();
        // Drop-down fields one can type in, without a name: the part inside has the same identifier in all of them
        if (combos)
        {
            for (int i = 0; i < Labels.Length; i++) { C.ComboBox combo = new C.ComboBox(); combo.IsEditable = true; combo.Items.Add("lamp"); Put(canvas, combo, Field(i)); }
            return Window("OrderWindow", canvas);
        }
        for (int i = 0; i < Labels.Length; i++)
        {
            C.TextBlock label = new C.TextBlock(); label.Text = Labels[i]; Put(canvas, label, new Rectangle(20, 24 + 40 * i, 120, 20));
            C.TextBox box = new C.TextBox(); box.Text = Content; box.Name = Ids[i]; Put(canvas, box, Field(i));
            C.Button button = new C.Button(); button.Content = Buttons[i]; Put(canvas, button, Button(i));
        }
        C.CheckBox check = new C.CheckBox(); check.Content = "Gift wrap"; Put(canvas, check, Check);
        C.ListBox list = new C.ListBox(); list.Name = "lstLines"; foreach (string row in Rows) list.Items.Add(row); Put(canvas, list, List);
        return Window("OrderWindow", canvas);
    }

    static W.Window WpfMenus()
    {
        C.Canvas canvas = new C.Canvas();
        C.Menu menu = new C.Menu();
        C.MenuItem orders = new C.MenuItem(); orders.Header = "Orders"; menu.Items.Add(orders);
        foreach (string text in new string[] { "Duplicate order", "Archive order" }) { C.MenuItem item = new C.MenuItem(); item.Header = text; orders.Items.Add(item); }
        C.ComboBox combo = new C.ComboBox(); combo.Name = "cmbCustomer"; foreach (string row in Rows) combo.Items.Add(row);
        combo.SelectedIndex = 0;
        Put(canvas, menu, new Rectangle(0, 0, Width, 24)); Put(canvas, combo, new Rectangle(150, 80, 200, 24));
        return Window("MenuWindow", canvas);
    }

    static W.Window Window(string name, C.Canvas canvas)
    {
        W.Window window = new W.Window();
        window.Title = Title; window.Name = name; window.Content = canvas;
        window.WindowStartupLocation = W.WindowStartupLocation.Manual; window.Left = 20; window.Top = 20;
        window.Width = Width + 16; window.Height = Height + 39;
        return window;
    }

    static void Put(C.Canvas canvas, W.FrameworkElement item, Rectangle at)
    {
        C.Canvas.SetLeft(item, at.X); C.Canvas.SetTop(item, at.Y); item.Width = at.Width; item.Height = at.Height;
        canvas.Children.Add(item);
    }

    // Plain Win32: the windows and controls of Windows itself, without any toolkit
    delegate IntPtr WndProc(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct WndClass { public uint style; public WndProc proc; public int a, b; public IntPtr instance, icon, cursor, background; public string menu, name; }
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern ushort RegisterClassW(ref WndClass c);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateWindowExW(uint ex, string cls, string name, uint style, int x, int y, int w, int h, IntPtr parent, IntPtr id, IntPtr instance, IntPtr p);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr DefWindowProcW(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessageW(IntPtr hwnd, uint message, IntPtr w, string l);
    [DllImport("user32.dll")] static extern IntPtr LoadCursor(IntPtr instance, IntPtr name);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern int GetMessageW(out WF.Message m, IntPtr hwnd, uint a, uint b);
    [DllImport("user32.dll")] static extern bool TranslateMessage(ref WF.Message m);
    [DllImport("user32.dll")] static extern bool IsDialogMessageW(IntPtr hwnd, ref WF.Message m);
    [DllImport("user32.dll")] static extern IntPtr DispatchMessageW(ref WF.Message m);
    [DllImport("user32.dll")] static extern void PostQuitMessage(int code);
    static WndProc proc = delegate(IntPtr hwnd, uint message, IntPtr w, IntPtr l)
    {
        if (message == 2) { PostQuitMessage(0); return IntPtr.Zero; }
        return DefWindowProcW(hwnd, message, w, l);
    };

    static IntPtr Child(IntPtr parent, string cls, string text, uint style, Rectangle at, int id)
    {
        return CreateWindowExW(0, cls, text, 0x50000000 | style, at.X, at.Y, at.Width, at.Height, parent, (IntPtr)id, IntPtr.Zero, IntPtr.Zero);
    }

    static void Win32()
    {
        WndClass c = new WndClass(); c.proc = proc; c.name = "DemoOrders"; c.background = (IntPtr)16; c.cursor = LoadCursor(IntPtr.Zero, (IntPtr)32512);
        RegisterClassW(ref c);
        IntPtr window = CreateWindowExW(0, "DemoOrders", Title, 0x10CF0000, 20, 20, Width + 16, Height + 39, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
        for (int i = 0; i < Labels.Length; i++)
        {
            Child(window, "STATIC", Labels[i], 0, new Rectangle(20, 24 + 40 * i, 120, 20), -1);
            Child(window, "EDIT", Content, 0x00810080, Field(i), 1000 + i);
            Child(window, "BUTTON", Buttons[i], 0x00010000, Button(i), 2000 + i);
        }
        Child(window, "BUTTON", "Gift wrap", 0x00010003, Check, 3000);
        IntPtr list = Child(window, "LISTBOX", "", 0x00A10100, List, 4000);
        foreach (string row in Rows) SendMessageW(list, 0x180, IntPtr.Zero, row);
        WF.Message m;
        while (GetMessageW(out m, IntPtr.Zero, 0, 0) > 0)
            if (!IsDialogMessageW(window, ref m)) { TranslateMessage(ref m); DispatchMessageW(ref m); }
    }
}
