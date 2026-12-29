"""Windows 10/11 x64. Only inspect the DJI RNDIS device and its IP adapter."""
import ctypes as C
from dataclasses import dataclass
from pathlib import Path
import socket, os, uuid, ipaddress

PNP = r'USB\VID_2CA3&PID_0020&MI_00'
TARGET='192.168.60.1'
NET=ipaddress.ip_network(TARGET+'/24',strict=False)
U=C.c_uint32
P=C.c_void_p
W=C.c_wchar_p

class SetupError(Exception): pass

@dataclass(frozen=True)
class Adapter:
    guid:str
    idx:int
    name:str
    up:bool
    ipv4:tuple

class Unicast(C.Structure):pass
Unicast._fields_=[('length',U),('flags',U),('next',C.POINTER(Unicast)),('addr',P),('size',C.c_int),('alignment',U),
    ('prefixorigin',U),('suffixorigin',U),('dad',U),('valid',U),('preferred',U),('lease',U),('prefix',C.c_ubyte)]

class Interface(C.Structure):pass
Interface._fields_=[('length',U),('idx',U),('next',C.POINTER(Interface)),('guid',C.c_char_p),
    ('first',C.POINTER(Unicast)),('any',P),('multi',P),('dns',P),('suffix',W),('description',W),
    ('name',W),('mac',C.c_ubyte*8),('maclen',U),('flags',U),('mtu',U),('kind',U),('oper',U)]

def interfaces():
    get=C.WinDLL('iphlpapi.dll').GetAdaptersAddresses
    get.argtypes=[U,U,P,P,C.POINTER(U)]
    get.restype=U
    n=U(16384)
    for _ in range(4):
        buf=C.create_string_buffer(n.value)
        result=get(socket.AF_INET,0x0e,None,buf,C.byref(n))
        if result!=111:break
    if result==232:return []
    if result:raise OSError('Windows adapter query failed (%d).'%result)
    return parse_interfaces(C.cast(buf,C.POINTER(Interface)))

def parse_interfaces(ptr):
    out=[]
    while ptr:
        iface=ptr.contents
        ip=iface.first
        addresses=[]
        while ip:
            item=ip.contents
            if item.addr and item.size>=8:
                addr=C.string_at(item.addr,8)
                if int.from_bytes(addr[:2],'little')==socket.AF_INET:
                    addresses.append((socket.inet_ntoa(addr[4:8]),item.prefix,item.dad))
            ip=item.next
        raw=(iface.guid or b'').decode('ascii','replace')
        try: guid=str(uuid.UUID(raw))
        except ValueError:guid=raw
        out.append(Adapter(guid,iface.idx,iface.name or 'USB',iface.oper==1,tuple(addresses)))
        ptr=iface.next
    return out

def devices():
    import winreg as reg
    locate=C.WinDLL('cfgmgr32.dll').CM_Locate_DevNodeW
    locate.argtypes=[C.POINTER(U),W,U]
    locate.restype=U
    base='SYSTEM\\CurrentControlSet\\'
    try:root=reg.OpenKey(reg.HKEY_LOCAL_MACHINE,base+'Enum\\'+PNP)
    except FileNotFoundError:return []
    found=[]
    with root:
        for i in range(reg.QueryInfoKey(root)[0]):
            sub=reg.EnumKey(root,i)
            node=U()
            if locate(C.byref(node),PNP+'\\'+sub,0)!=0:continue
            try:
                with reg.OpenKey(root,sub) as key:
                    driver=reg.QueryValueEx(key,'Driver')[0]
                    service=reg.QueryValueEx(key,'Service')[0]
                if 'rndis' not in service.lower():
                    found.append(None);continue
                with reg.OpenKey(reg.HKEY_LOCAL_MACHINE,base+'Control\\Class\\'+driver) as net:
                    found.append(str(uuid.UUID(reg.QueryValueEx(net,'NetCfgInstanceId')[0])))
            except (FileNotFoundError,ValueError):found.append(None)
    return found

def choose(ids,adapters):
    if not ids:raise SetupError('No Goggles 3 USB interface detected. Enable OTG Wired Connection to Computer in Settings > About, reconnect a USB data cable and close other goggles apps.')
    if len(ids)!=1:raise SetupError('Connect only one pair of Goggles 3.')
    matches=[a for a in adapters if a.guid==ids[0] and a.idx>0]
    if not ids[0] or len(matches)!=1:
        raise SetupError('The goggles are present but their Microsoft RNDIS network adapter is missing or disabled. Check Device Manager > Network adapters. See START HERE.txt. Drift has not changed any drivers.')
    a=matches[0]
    if not a.up:raise SetupError('The Goggles 3 network link is down. Check the cable and OTG, then reconnect.')
    for other in adapters:
        if other!=a and other.up and any(ipaddress.ip_address(addr) in NET for addr,_,_ in other.ipv4):
            raise SetupError('Another network uses 192.168.60.x. Disconnect the conflicting network before connecting the goggles.')
    if any(ip==TARGET and prefix==24 and dad==4 for ip,prefix,dad in a.ipv4):return a,True
    if any(ip==TARGET and dad!=4 for ip,prefix,dad in a.ipv4):
        raise SetupError('Windows is checking the goggles address or found a duplicate. Wait a moment and try again.')
    if any(not ipaddress.ip_address(ip).is_link_local and ip not in ('0.0.0.0',TARGET) for ip,_,_ in a.ipv4):
        raise SetupError('The goggles adapter already has custom IPv4 settings. Drift left them alone. See the manual option in START HERE.txt.')
    return a,False

def inspect():
    return choose(devices(),interfaces())

def request_address(expected):
    # Recheck the device identity after the confirmation dialog. Only netsh runs elevated.
    current,ready=inspect()
    if current!=expected:raise SetupError('USB device or network settings changed. Check the connection again.')
    if ready:return
    if not 0<current.idx<2**32:raise SetupError('Invalid interface index.')
    system=Path(os.environ['SystemRoot'])/'System32'
    launch=C.WinDLL('shell32.dll').ShellExecuteW
    launch.argtypes=[P,W,W,W,W,C.c_int]
    launch.restype=C.c_ssize_t
    args=f'interface ipv4 set address name={current.idx:d} source=static address={TARGET} mask=255.255.255.0 gateway=none store=active'
    result=launch(None,'runas',str(system/'netsh.exe'),args,str(system),0)
    if result<=32:raise SetupError('Windows did not start network setup. If you declined the prompt, the address was not changed.')
