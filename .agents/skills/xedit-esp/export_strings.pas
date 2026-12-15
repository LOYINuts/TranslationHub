unit UserScript;

// Replace TARGET and OUTFILE before running.
const
  TARGET = 'TARGET_PLUGIN.esp';
  OUTFILE = 'C:\Temp\xedit-export.json';

var
  root: TJsonObject;
  arr: TJsonArray;
  cnt: integer;

procedure Scan(e: IInterface; recSig, recEdid: string);
var
  i: integer;
  item: TJsonObject;
  dt: integer;
  val: string;
begin
  dt := DefType(e);
  if (dt = dtLString) or (dt = dtLenString) then begin
    val := GetEditValue(e);
    if val <> '' then begin
      item := arr.AddObject;
      item.S['rec'] := recSig;
      item.S['edid'] := recEdid;
      item.S['field'] := Signature(e);
      item.S['path'] := PathName(e);
      item.S['value'] := val;
      item.I['def'] := dt;
      Inc(cnt);
    end;
  end;
  for i := 0 to Pred(ElementCount(e)) do
    Scan(ElementByIndex(e, i), recSig, recEdid);
end;

function Initialize: integer;
begin
  root := TJsonObject.Create;
  root.S['plugin'] := TARGET;
  arr := root.A['entries'];
  cnt := 0;
  Result := 0;
end;

function Process(e: IInterface): integer;
var
  recEdid: string;
  edidElem: IInterface;
begin
  Result := 0;
  if not SameText(GetFileName(GetFile(e)), TARGET) then Exit;
  recEdid := '';
  edidElem := ElementBySignature(e, 'EDID');
  if edidElem <> nil then
    recEdid := GetEditValue(edidElem);
  Scan(e, Signature(e), recEdid);
end;

function Finalize: integer;
begin
  root.I['count'] := cnt;
  root.SaveToFile(OUTFILE, False, TEncoding.UTF8, True);
  root.Free;
  AddMessage('EXPORTED ' + IntToStr(cnt));
  Result := 0;
end;

end.
