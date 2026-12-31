Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$cfgPath = 'F:\workbuddy\2026-12-27-21-18-25\ashare-env-board\config\ifind.local.json'

$form = New-Object System.Windows.Forms.Form
$form.Text = 'iFinD Login'
$form.Size = New-Object System.Drawing.Size(420, 250)
$form.StartPosition = 'CenterScreen'
$form.Topmost = $true

$lblTip = New-Object System.Windows.Forms.Label
$lblTip.Location = New-Object System.Drawing.Point(20, 15)
$lblTip.Size = New-Object System.Drawing.Size(370, 40)
$lblTip.Text = 'Enter your iFinD trial account. Saved locally only (not uploaded).'
$form.Controls.Add($lblTip)

$lblU = New-Object System.Windows.Forms.Label
$lblU.Location = New-Object System.Drawing.Point(20, 65)
$lblU.Size = New-Object System.Drawing.Size(75, 25)
$lblU.Text = 'Username:'
$form.Controls.Add($lblU)

$txtU = New-Object System.Windows.Forms.TextBox
$txtU.Location = New-Object System.Drawing.Point(100, 62)
$txtU.Size = New-Object System.Drawing.Size(280, 25)
$form.Controls.Add($txtU)

$lblP = New-Object System.Windows.Forms.Label
$lblP.Location = New-Object System.Drawing.Point(20, 105)
$lblP.Size = New-Object System.Drawing.Size(75, 25)
$lblP.Text = 'Password:'
$form.Controls.Add($lblP)

$txtP = New-Object System.Windows.Forms.TextBox
$txtP.Location = New-Object System.Drawing.Point(100, 102)
$txtP.Size = New-Object System.Drawing.Size(280, 25)
$txtP.UseSystemPasswordChar = $true
$form.Controls.Add($txtP)

$btn = New-Object System.Windows.Forms.Button
$btn.Location = New-Object System.Drawing.Point(100, 150)
$btn.Size = New-Object System.Drawing.Size(200, 36)
$btn.Text = 'Save and Login'
$btn.DialogResult = [System.Windows.Forms.DialogResult]::OK
$form.AcceptButton = $btn
$form.Controls.Add($btn)

$form.Add_Shown({ $form.Activate(); $txtU.Focus() })
$res = $form.ShowDialog()
if ($res -ne [System.Windows.Forms.DialogResult]::OK) { exit 2 }

$u = $txtU.Text.Trim()
$p = $txtP.Text
if ([string]::IsNullOrWhiteSpace($u) -or [string]::IsNullOrWhiteSpace($p)) { exit 3 }

$cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$out = [ordered]@{ sdk_dir = $cfg.sdk_dir; username = $u; password = $p } | ConvertTo-Json
[System.IO.File]::WriteAllText($cfgPath, $out, (New-Object System.Text.UTF8Encoding($false)))
exit 0
