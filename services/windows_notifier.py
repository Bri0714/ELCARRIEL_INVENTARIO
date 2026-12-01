"""Adaptador Windows: datos XML por stdin, nunca interpolados como comandos."""
import base64
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET


class WindowsNotifier:
    def send(self,notice):
        if os.name!='nt':
            raise RuntimeError('Notificaciones disponibles únicamente en Windows')
        import winreg
        app_id='ElCarriel.Inventario'
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,rf'Software\Classes\AppUserModelId\{app_id}') as key:
            winreg.SetValueEx(key,'DisplayName',0,winreg.REG_SZ,'EL CARRIEL')
        root=ET.Element('toast')
        binding=ET.SubElement(ET.SubElement(root,'visual'),'binding',template='ToastGeneric')
        for text in ('Préstamo vencido · '+notice.code,notice.asset,
                     f'Responsable: {notice.responsible} · Venció: {notice.due}'):
            ET.SubElement(binding,'text').text=text[:300]
        payload=base64.b64encode(ET.tostring(root,encoding='utf-8')).decode('ascii')
        script="""
$ErrorActionPreference='Stop'
[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime] | Out-Null
$xml=New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())))
$toast=[Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier=[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('ElCarriel.Inventario')
$notifier.Show($toast)
"""
        command=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        exe=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.run([str(exe),'-NoProfile','-NonInteractive','-EncodedCommand',command],
                       input=payload,text=True,capture_output=True,check=True,timeout=20,
                       creationflags=subprocess.CREATE_NO_WINDOW)
