import os,sys,gi,cairo,subprocess
os.environ.update(DISPLAY=':0',GDK_BACKEND='x11')
gi.require_version('Gtk','3.0')
gi.require_version('GdkX11','3.0')
from gi.repository import Gtk,Gdk,GLib,GdkX11
w=Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
w.set_title('Sky 3rd Turbo')
w.set_accept_focus(False)
w.set_focus_on_map(False)
w.set_decorated(False)
w.set_app_paintable(True)
s=w.get_screen()
w.set_visual(s.get_rgba_visual())
width,height=s.get_root_window().get_width(),s.get_root_window().get_height()
w.set_default_size(width,height)
w.move(0,0)
import math,time
tau=math.tau
z=width/1920
from gi.repository import GdkPixbuf
pix=GdkPixbuf.Pixbuf.new_from_file_at_scale(os.path.join(os.path.dirname(__file__),'gear.png'),256,256,True)
sprite=Gdk.cairo_surface_create_from_pixbuf(pix,1,None)
def draw(_,c):
 c.set_operator(cairo.OPERATOR_SOURCE);c.set_source_rgba(0,0,0,0);c.paint()
 c.set_operator(cairo.OPERATOR_OVER)
 c.scale(z,z); c.translate(1851,71)
 def rotor():
  c.scale(100/256,100/256)
  c.set_source_surface(sprite,-128,-130);c.get_source().set_filter(cairo.FILTER_BEST);c.paint()
 c.save();c.rotate(time.monotonic()*tau/6);rotor();c.restore()
 c.save();c.arc(0,0,10,0,tau);c.clip();rotor();c.restore()
 dark=(.09,.15,.23,.92)
 white=(1,.99,.92,.98)
 c.move_to(-220,-14);c.line_to(-62,-14);c.line_to(-45,14);c.line_to(-204,14);c.close_path()
 c.set_line_width(2);c.set_source_rgba(*dark);c.stroke_preserve();c.set_source_rgba(*white);c.fill()
 c.select_font_face('DejaVu Sans',cairo.FONT_SLANT_NORMAL,cairo.FONT_WEIGHT_BOLD)
 c.set_source_rgb(.13,.25,.36);c.set_font_size(14);c.move_to(-204,5);c.show_text('High-Speed Mode')
 return True
def animate():
 if not w.get_visible():return False
 w.queue_draw_area(int(1635*z),int(14*z),int(270*z)+2,int(116*z)+2)
 return True
w.connect('draw',draw);w.realize()
win=w.get_window();win.set_pass_through(True)
subprocess.run(['xprop','-id',hex(win.get_xid()),'-f','GAMESCOPE_NO_FOCUS','32c','-set','GAMESCOPE_NO_FOCUS','1'])
subprocess.run(['xprop','-id',hex(win.get_xid()),'-f','STEAM_OVERLAY','32c','-set','STEAM_OVERLAY','1'],check=True)
def incoming(source,cond):
 line=sys.stdin.readline()
 if not line:Gtk.main_quit();return False
 if line.strip()=='1':w.show_all();w.queue_draw();GLib.timeout_add(50,animate)
 else:Gtk.main_quit();return False
 return True
GLib.io_add_watch(sys.stdin,GLib.IO_IN|GLib.IO_HUP,incoming)
Gtk.main()
