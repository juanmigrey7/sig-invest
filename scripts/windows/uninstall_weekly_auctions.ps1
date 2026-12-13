# Removes the weekly auction task created by install_weekly_auctions.ps1.
Unregister-ScheduledTask -TaskName "SIG Invest - weekly auctions" -Confirm:$false
