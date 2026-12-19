"""Native Tk Canvas card items, no embedded child windows.
All methods are called on the Tk thread; each slot owns its PhotoImage reference.
"""
from . import ui_layout as theme

class CanvasCard:
    def __init__(self, canvas):
        self.canvas=canvas
        self.tag=f'card-slot-{id(self)}'
        opts={'tags':(self.tag,'resource-card')}
        self.background=canvas.create_rectangle(0,0,0,0,fill=theme.CARD,outline='#343b48',**opts)
        self.cover=canvas.create_rectangle(0,0,0,0,fill='#171b22',outline='',**opts)
        self.bitmap=canvas.create_image(0,0,**opts)
        self.placeholder=canvas.create_text(0,0,fill='#87919e',font=('Microsoft YaHei UI',9),justify='center',**opts)
        self.check=canvas.create_rectangle(0,0,0,0,fill='#161a22',outline='#8994a2',**opts)
        self.tick=canvas.create_text(0,0,fill=theme.ACCENT,font=('Microsoft YaHei UI',10,'bold'),**opts)
        self.status=canvas.create_text(0,0,anchor='ne',fill=theme.MUTED,font=('Microsoft YaHei UI',8),**opts)
        self.title=canvas.create_text(0,0,anchor='nw',fill=theme.TEXT,font=('Microsoft YaHei UI',9,'bold'),**opts)
        self.subtitle=canvas.create_text(0,0,anchor='nw',fill=theme.MUTED,font=('Microsoft YaHei UI',8),**opts)
        self.position=None;self.image=None;self.checked=False;self.item=None;self.status_text=''
        canvas.itemconfigure(self.tag,state='hidden')
    def bind_item(self,item,checked,status,placeholder):
        self.item=item
        self.canvas.itemconfigure(self.title,text=item['title'])
        self.canvas.itemconfigure(self.subtitle,text=item['subtitle'])
        self.set_checked(checked);self.set_status(status,theme.GOOD if status in ('大小匹配','角色资料') else theme.MUTED)
        self.set_image(None,placeholder)
        self.canvas.itemconfigure(self.tag,state='normal')
    def place(self,x,y,w,h):
        position=(x,y,w,h)
        if position==self.position:return
        c=self.canvas;self.position=position
        c.coords(self.background,x,y,x+w,y+h)
        c.coords(self.cover,x+8,y+31,x+w-8,y+147)
        c.coords(self.bitmap,x+w/2,y+89);c.coords(self.placeholder,x+w/2,y+89)
        c.coords(self.check,x+8,y+8,x+22,y+22);c.coords(self.tick,x+15,y+15)
        c.coords(self.status,x+w-8,y+8);c.coords(self.title,x+8,y+155);c.coords(self.subtitle,x+8,y+204)
        c.itemconfigure(self.title,width=max(1,w-16));c.itemconfigure(self.subtitle,width=max(1,w-16));c.itemconfigure(self.placeholder,width=max(1,w-20))
    def set_checked(self,checked):
        self.checked=bool(checked);self.canvas.itemconfigure(self.tick,text='✓' if checked else '')
    def set_status(self,text,color):
        self.status_text=text;self.canvas.itemconfigure(self.status,text=text,fill=color)
    def set_image(self,photo,text=''):
        self.canvas.itemconfigure(self.bitmap,image=photo if photo is not None else '')
        self.canvas.itemconfigure(self.placeholder,text='' if photo is not None else text)
        self.image=photo
    def hide(self):
        self.canvas.itemconfigure(self.tag,state='hidden');self.set_image(None);self.item=None
    def destroy(self):
        self.canvas.delete(self.tag);self.image=None;self.item=None
