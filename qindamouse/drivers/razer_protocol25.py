"""Wired Basilisk V3, from its exact Synapse 4 WebHID configuration client.

Only PID 0099 is enabled here. Shared SDK methods alone do not establish a
model capability. See docs/protocols/razer-basilisk-v3.md for source offsets,
storage selectors and the features intentionally absent from this codec.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, check_action
from .razer import RazerDriver, POLLING_INTERVALS, _checksum, _report

BUTTON_IDS = {"left":1,"right":2,"middle":3,"back":4,"forward":5,
              "wheel-up":9,"wheel-down":10,"profile":14,"sniper":15,
              "tilt-left":52,"tilt-right":53,"dpi-up":96,"scroll-mode":106}
MOUSE_CODES = {"left":1,"right":2,"middle":3,"back":4,"forward":5}
SCROLL_CODES = {"up":9,"down":10,"left":104,"right":105}
SETTINGS = {"wheel-mode":(0x0294,0x0214,2),
            "scroll-acceleration":(0x0296,0x0216,2),
            "smart-reel":(0x0297,0x0217,80)}


def _integer(value, low, high):
    return isinstance(value,int) and not isinstance(value,bool) and low<=value<=high


@register
class RazerProtocol25Driver(RazerDriver):
    family = "razer-protocol25"
    pace_ms = 5
    reply_attempts = 200              # <= 1 second of paced response reads
    skip_stale_replies = True
    unavailable_features = frozenset({"software-macros","app-profiles",
                                      "action:text","action:command","action:host-macro",
                                      "action:launch"})

    def _wired_channel(self):
        from ..hidraw import report_sizes
        if self.spec.id!='razer-basilisk-v3' or self.node is None or \
                (self.node.vid,self.node.pid)!=(0x1532,0x0099):return False
        try:return report_sizes(self.node.report_descriptor)['feature'].get(0)==90
        except ValueError:return False

    def open(self):
        if not self._wired_channel():
            raise NotSupported('Basilisk V3: no matching 90-byte configuration feature collection')
        super().open()

    def _get(self,command,size,prefix=b''):
        if not self._wired_channel():raise NotSupported('Basilisk V3: configuration channel unavailable')
        return self._exchange(_report(command,prefix+bytes(size-len(prefix))))

    def _exchange(self,request):
        # The vendor rotates transaction IDs. Reusing 1f for adjacent getters
        # of the same command could accept a delayed reply from the last call.
        self._transaction_id=getattr(self,'_transaction_id',0)%30+1
        wire=bytearray(request);wire[2]=self._transaction_id
        return super()._exchange(bytes(wire))

    def _reply_size(self,command,requested,returned):
        if command in (0x0005,0x020c,0x0405,0x0406,0x0214,0x0216,0x0217):
            return 0<=returned<=80  # the SDK acknowledges status, not an echoed payload
        return returned in {0x028c:(10,),0x0297:(2,80)}.get(command,(requested,))

    def _active_profile(self):
        value=self._get(0x0584,1)[0]
        if not 1<=value<=5:raise DriverError(f'Basilisk V3: invalid onboard profile {value}')
        return value

    def _dpi_value(self,value):
        return _integer(value,self.spec.dpi.min,self.spec.dpi.max) and value%self.spec.dpi.step==0

    def _decode_binding(self,raw):
        function,size=raw[3:5];data=raw[5:5+size]
        if function==0 and size==0:return {'kind':'disabled'}
        if function==1 and size==1:
            if data[0] in MOUSE_CODES.values():
                return act.make('mouse',button=next(k for k,v in MOUSE_CODES.items() if v==data[0]))
            if data[0] in SCROLL_CODES.values():
                return act.make('scroll',dir=next(k for k,v in SCROLL_CODES.items() if v==data[0]))
        if function==2 and size==2:return act.make('key',mods=data[0],usage=data[1])
        if function==11 and data==b'\1':return {'kind':'double-click'}
        if function==12 and data==b'\1':return {'kind':'layer-shift'}
        if function==6:
            if size==1 and data[0] in (1,2,6):
                return act.make('dpi',op={1:'up',2:'down',6:'cycle'}[data[0]])
            if size==5 and data[0]==5 and data[1:3]==data[3:5] and \
                    self._dpi_value(int.from_bytes(data[1:3],'big')):
                return act.make('dpi',op='shift',dpi=int.from_bytes(data[1:3],'big'))
        # This is deliberately distinct from "Factory default". The complete
        # record is retained even when QindaMouse cannot name its function.
        return {'kind':'preserve'}

    def read(self):
        profile_id=self._active_profile()
        firmware=self._get(0x0081,2)
        interval=self._get(0x0085,1)[0]
        rates={v:k for k,v in POLLING_INTERVALS.items()}
        if interval not in rates:raise DriverError('Basilisk V3: unrecognised polling interval')
        current=self._get(0x0485,7,b'\0')
        table=self._get(0x0486,80,b'\1')
        if current[0]!=0 or table[0]!=1 or not 1<=table[2]<=5 or not 1<=table[1]<=table[2]:
            raise DriverError('Basilisk V3: malformed DPI storage selector/count/active stage')
        stages=[];ids=set()
        for i in range(table[2]):
            row=table[3+i*7:10+i*7]
            x,y=int.from_bytes(row[1:3],'big'),int.from_bytes(row[3:5],'big')
            if not 1<=row[0]<=5 or row[0] in ids or not self._dpi_value(x) or not self._dpi_value(y):
                raise DriverError('Basilisk V3: malformed DPI stage')
            ids.add(row[0]);stages.append(DpiStage(x,y))
        buttons={};records={}
        for key,button_id in BUTTON_IDS.items():
            for mode in (0,1):
                binding=key+('@hypershift' if mode else '')
                raw=self._get(0x028c,10,bytes((1,button_id,mode)))
                if raw[:2]!=bytes((1,button_id)) or raw[2] not in (0,mode) or raw[4]>5:
                    raise DriverError('Basilisk V3: mismatched button assignment record')
                # Firmware 1.2 returns mode=0 for both normal and Hypershift.
                # The request selector determines the returned assignment;
                # retain that selector when constructing a future write.
                raw=raw[:2]+bytes((mode,))+raw[3:]
                buttons[binding]=self._decode_binding(raw);records[binding]=raw.hex()
        settings={}
        for key,(getter,_,size) in SETTINGS.items():
            raw=self._get(getter,size,b'\1')
            if raw[0]!=1 or raw[1] not in (0,1):
                raise DriverError(f'Basilisk V3: invalid {key} reply')
            settings[key]=raw[1] if key=='wheel-mode' else bool(raw[1])
        if self._active_profile()!=profile_id:
            raise DriverError('Basilisk V3: onboard profile changed during the read; retrying discovery is safe')
        self._profile_id=profile_id
        info={'firmware':'.'.join(map(str,firmware)), 'onboard-profile':profile_id,
              'configuration':'Current onboard profile; other onboard slots are preserved',
              '_razer_dpi_table':table.hex(),'_razer_current_dpi':current.hex(),
              '_razer_bindings':records}
        config=MouseConfig([ProfileConfig(buttons,DpiConfig(stages,table[1]-1),rates[interval],
                                         settings=settings)],info=info)
        self._snapshot=config.copy()
        return config

    def status(self):
        raw=self._get(0x0485,7,b'\0')
        if raw[0]!=0:raise DriverError('Basilisk V3: invalid current DPI selector')
        result={'dpi':int.from_bytes(raw[1:3],'big')}
        if self._active_profile()!=self._profile_id:result['configuration_changed']=True
        return result

    def factory_config(self):
        raise NotSupported('Basilisk V3: complete factory profile/lighting reset is not decoded; '
                           'individual button defaults are available')

    def backup(self):
        return {'family':self.family,'restore_supported':False,
                'config':self._snapshot.to_dict()}

    def _encode_binding(self,key,action,old):
        raw=bytearray.fromhex(old.info['_razer_bindings'][key])
        kind=action.get('kind')
        if kind=='preserve':return bytes(raw)
        button=key.partition('@')[0]
        if kind=='default':
            if button in MOUSE_CODES:function,data=1,bytes((MOUSE_CODES[button],))
            elif button in ('wheel-up','wheel-down'):function,data=1,bytes((BUTTON_IDS[button],))
            elif button in ('tilt-left','tilt-right'):
                function,data=14,bytes((9 if button=='tilt-left' else 10,0,142))
            elif button=='dpi-up':function,data=6,b'\6'
            elif button=='sniper':function,data=6,b'\5\x01\x90\x01\x90'
            elif button=='profile':function,data=7,b'\4'
            elif button=='scroll-mode':function,data=18,b'\1'
            else:raise NotSupported('Basilisk V3: unknown factory button')
        elif kind=='disabled':function,data=0,b''
        elif kind=='mouse':function,data=1,bytes((MOUSE_CODES[action['button']],))
        elif kind=='scroll':function,data=1,bytes((SCROLL_CODES[action['dir']],))
        elif kind=='key':function,data=2,bytes((action['mods'],action['usage']))
        elif kind=='double-click':function,data=11,b'\1'
        elif kind=='layer-shift':function,data=12,b'\1'
        elif kind=='dpi':
            function=6
            if action['op'] in ('up','down','cycle'):data=bytes(({'up':1,'down':2,'cycle':6}[action['op']],))
            elif action['op']=='shift' and self._dpi_value(action['dpi']):
                data=b'\5'+action['dpi'].to_bytes(2,'big')*2
            else:raise NotSupported('Basilisk V3: unsupported DPI button function')
        else:raise NotSupported('Basilisk V3: unsupported button function')
        raw[3:10]=bytes((function,len(data)))+data+bytes(5-len(data))
        return bytes(raw)

    def plan(self,old,new):
        if len(old.profiles)!=1 or len(new.profiles)!=1 or new.active_profile!=0 or \
                new.macros!=old.macros or new.settings!=old.settings:
            raise NotSupported('Basilisk V3: only the current onboard profile is editable')
        a,b=old.profile(),new.profile()
        if set(a.buttons)!=set(b.buttons) or set(a.settings)!=set(b.settings) or a.lighting!=b.lighting:
            raise NotSupported('Basilisk V3: incomplete bindings/settings or unsupported lighting edit')
        steps=[]
        for change in diff(old,new):
            label=change.describe(self.spec)
            if change.kind=='button':
                action=act.normalize(change.new)
                problem=check_action(self.spec,action)
                if problem:raise NotSupported(problem)
                payload=self._encode_binding(change.key,action,old)
                steps.append(WriteStep('feature',_report(0x020c,payload),label))
            elif change.kind=='polling' and _integer(change.new,1,1000) and change.new in self.spec.polling:
                steps.append(WriteStep('feature',_report(0x0005,bytes((POLLING_INTERVALS[change.new],))),label))
            elif change.kind=='dpi':
                dpi=change.new
                if not 1<=len(dpi.stages)<=5 or not _integer(dpi.active,0,len(dpi.stages)-1):
                    raise NotSupported('Basilisk V3: DPI requires 1–5 stages and a valid active stage')
                previous=bytes.fromhex(old.info['_razer_dpi_table']);table=bytearray(previous)
                table[:3]=bytes((1,dpi.active+1,len(dpi.stages)))
                used=set()
                for i,stage in enumerate(dpi.stages):
                    y=stage.x if stage.y is None else stage.y
                    if not stage.enabled or stage.color is not None or \
                            not self._dpi_value(stage.x) or not self._dpi_value(y):
                        raise NotSupported('Basilisk V3: DPI values must be 100–26000 in steps of 50')
                    row=3+7*i
                    ident=previous[row] if i<previous[2] else next(n for n in range(1,6) if n not in used)
                    used.add(ident);table[row]=ident
                    table[row+1:row+5]=stage.x.to_bytes(2,'big')+y.to_bytes(2,'big')
                    if i>=previous[2]:table[row+5:row+7]=b'\0\0'
                steps.append(WriteStep('feature',_report(0x0406,bytes(table[:3+7*len(dpi.stages)])),label))
                active=dpi.stages[dpi.active];y=active.x if active.y is None else active.y
                current=bytes.fromhex(old.info['_razer_current_dpi'])
                payload=b'\0'+active.x.to_bytes(2,'big')+y.to_bytes(2,'big')+current[5:7]
                steps.append(WriteStep('feature',_report(0x0405,payload),'apply current X/Y DPI'))
            elif change.kind=='setting' and change.key in SETTINGS:
                setting=self.spec.setting(change.key)
                if setting.problem(change.new):raise NotSupported(setting.problem(change.new))
                _,setter,size=SETTINGS[change.key]
                payload=bytes((1,int(change.new)))+bytes(size-2)
                steps.append(WriteStep('feature',_report(setter,payload),label))
            else:raise NotSupported(f'Basilisk V3: unsupported {change.kind} edit')
        # Reject destructive omissions which diff deliberately ignores (None,
        # removed entries); source-derived info is not user-editable state.
        if b.dpi is None or b.polling is None:
            raise NotSupported('Basilisk V3: missing DPI/polling state')
        return steps

    def execute(self,steps,progress=None):
        if not self._wired_channel() or not hasattr(self,'_snapshot'):
            raise NotSupported('Basilisk V3: read a valid configuration before writing')
        steps=list(steps)
        # Reconstruct the finite allowed writes from the last complete device
        # read. Raw execute cannot reach reset, update, profile switching or
        # arbitrary SDK commands. Validate the entire batch before any I/O.
        features=set()
        for step in steps:
            data=step.data
            if step.op!='feature' or len(data)!=91 or data[:6]!=b'\0\0\x1f\0\0\0' or \
                    data[89]!=_checksum(data) or data[90]!=0:
                raise NotSupported('Basilisk V3: invalid write frame')
            command=int.from_bytes(data[7:9],'big');size=data[6];payload=data[9:9+size]
            if size>80 or any(data[9+size:89]):raise NotSupported('Basilisk V3: invalid payload padding')
            old=self._snapshot;trial=old.copy()
            if command==0x0005 and size==1:
                rates={v:k for k,v in POLLING_INTERVALS.items()};hz=rates.get(payload[0])
                if hz not in self.spec.polling:raise NotSupported('Basilisk V3: invalid polling write')
                trial.profile().polling=hz;features.add('polling')
            elif command==0x0406 and size>=10 and payload[0]==1 and size==3+7*payload[2]:
                count=payload[2]
                if not 1<=count<=5:raise NotSupported('Basilisk V3: invalid DPI count')
                trial.profile().dpi=DpiConfig([DpiStage(int.from_bytes(payload[4+7*i:6+7*i],'big'),
                    int.from_bytes(payload[6+7*i:8+7*i],'big')) for i in range(count)],payload[1]-1)
                features.update(('dpi','dpi-xy'))
            elif command==0x0405 and size==7 and payload[0]==0:
                x,y=int.from_bytes(payload[1:3],'big'),int.from_bytes(payload[3:5],'big')
                raw=bytes.fromhex(old.info['_razer_current_dpi'])
                if not self._dpi_value(x) or not self._dpi_value(y) or payload[5:7]!=raw[5:7]:
                    raise NotSupported('Basilisk V3: invalid current DPI write')
                features.update(('dpi','dpi-xy'));continue
            elif command==0x020c and size==10:
                key=next((k for k,r in old.info['_razer_bindings'].items()
                          if bytes.fromhex(r)[:3]==payload[:3]),None)
                if key is None:raise NotSupported('Basilisk V3: invalid binding selector')
                action=self._decode_binding(payload)
                if action['kind']=='preserve':
                    default=self._encode_binding(key,{'kind':'default'},old)
                    if payload!=default:raise NotSupported('Basilisk V3: unsupported binding record')
                    action={'kind':'default'}
                trial.profile().buttons[key]=action;features.update(('buttons','layers','action:'+action['kind']))
            elif command in {s for _,s,_ in SETTINGS.values()}:
                key=next(k for k,v in SETTINGS.items() if v[1]==command)
                if size!=SETTINGS[key][2] or payload[0]!=1 or payload[1] not in (0,1) or any(payload[2:]):
                    raise NotSupported('Basilisk V3: invalid wheel setting write')
                trial.profile().settings[key]=payload[1] if key=='wheel-mode' else bool(payload[1])
                features.add('setting:'+key)
            else:raise NotSupported('Basilisk V3: unsupported write command')
            # Reconstruct each write, including opaque fields, independently
            # of the supplied frame. An unchanged value is idempotent.
            equivalent=False
            if command==0x020c:
                equivalent=payload==bytes.fromhex(old.info['_razer_bindings'][key]) or \
                           payload==self._encode_binding(key,action,old)
            elif command==0x0005:equivalent=True  # a validated interval is idempotent
            elif command in {s for _,s,_ in SETTINGS.values()}:equivalent=True
            elif command==0x0406:
                previous=bytes.fromhex(old.info['_razer_dpi_table'])
                equivalent=payload==previous[:size]
            if not equivalent and data not in {p.data for p in self.plan(old,trial)}:
                raise NotSupported('Basilisk V3: write does not preserve the read configuration')
        with self.gate.for_features(self.spec,features):
            for index,step in enumerate(steps):
                if self._active_profile()!=self._profile_id:
                    raise DriverError('Basilisk V3: onboard profile changed; reread before applying edits')
                if progress:progress(index,len(steps),step.label)
                self._exchange(step.data)

    def write(self,old,new,progress=None):
        steps=self.plan(old,new)
        self.execute(steps,progress)
        if steps:
            actual=self.read()
            # MouseSession commits this object after write() returns. Keep its
            # opaque records and hardware-decoded values in step with reads.
            new.profiles=actual.profiles
            new.info=actual.info
        return steps
