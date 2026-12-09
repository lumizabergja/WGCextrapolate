$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (!(Test-Path '.\FG.exe')) {throw 'FG.exe is not built here.'}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$Form = New-Object Windows.Forms.Form
$Form.Text='FG InputDriven V1 - 60 to 320'
$Form.Width=620; $Form.Height=300; $Form.StartPosition='CenterScreen'
$List=New-Object Windows.Forms.ComboBox
$List.Left=18;$List.Top=28;$List.Width=560;$List.DropDownStyle='DropDownList'
$Apps=@(Get-Process | Where-Object {$_.MainWindowHandle -ne 0 -and $_.Id -ne $PID} | Sort-Object ProcessName)
foreach($App in $Apps){[void]$List.Items.Add("$($App.ProcessName) [$($App.Id)] - $($App.MainWindowTitle)")}
if($List.Items.Count -gt 0){$List.SelectedIndex=0}
$Form.Controls.Add($List)
$Fields=@();$Labels=@('Yaw degrees/count','Pitch degrees/count','Horizontal FOV','Input-age offset (ms)');$Defaults=@('0.033','0.033','90','0')
for($i=0;$i -lt 4;$i++){
    $Label=New-Object Windows.Forms.Label;$Label.Text=$Labels[$i];$Label.Left=18;$Label.Top=65+32*$i;$Label.Width=240;$Form.Controls.Add($Label)
    $Field=New-Object Windows.Forms.TextBox;$Field.Text=$Defaults[$i];$Field.Left=260;$Field.Top=62+32*$i;$Field.Width=130;$Form.Controls.Add($Field);$Fields+=$Field
}
$Button=New-Object Windows.Forms.Button;$Button.Text='Start FG';$Button.Left=420;$Button.Top=190;$Button.Width=158;$Button.Height=35;$Form.Controls.Add($Button)
$Button.Add_Click({
    if($List.SelectedIndex -lt 0){return}
    $Values=@();foreach($Field in $Fields){$v=0.0;if(![double]::TryParse($Field.Text,[Globalization.NumberStyles]::Float,[Globalization.CultureInfo]::InvariantCulture,[ref]$v)){[void][Windows.Forms.MessageBox]::Show('Enter numeric values using a dot.');return};$Values+=$v.ToString([Globalization.CultureInfo]::InvariantCulture)}
    $Target=$Apps[$List.SelectedIndex].Id
    Start-Process -FilePath (Join-Path $PSScriptRoot 'FG.exe') -ArgumentList (@([string]$Target)+$Values) -WorkingDirectory $PSScriptRoot
    $Form.Close()
})
[void]$Form.ShowDialog()
