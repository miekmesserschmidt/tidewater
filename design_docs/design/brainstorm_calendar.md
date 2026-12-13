

calendar
==========

{root}/cache/calendars/{name}/data
{root}/cache/calendars/{name}/ics # raw ics data

{root}/std/calendars # default symlink to {root}/cache/calendars


command:
    tidewater-calendar set {name} {optional color} {ics url (optional if exists)} 
    tidewater-calendar rm name 
    tidewater-calendar ls 
    tidewater-calendar refresh {optional name} # no name then refresh all calendars

    store url in json format
    {root}/cache/calendars/{name}/data


daemon:
    
    monitors {root}/std/calendars

    any addition to calendars should call refresh on the added calendar.
    
    refresh calendars with update cadence in config 
    tidewater-calendar refresh 







