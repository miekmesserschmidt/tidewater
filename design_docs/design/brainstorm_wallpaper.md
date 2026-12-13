

wallpaper
==========


command:
    tidewater-wallpaper set {path to image}

    symlink 
    {root}/std/wallpaper
    to path


wallpaper-colors
==========

    std endpoints:

    {root}/std/color-profile                # defaults to symlink to {root}/std/color-profile-of-wallpaper
    {root}/std/color-profile-of-wallpaper   # symlinks to current wallpaper color profile
    {root}/std/color-profile-name           # json, name if config of profile computer 

config specifies a list of:
    terminal command for computing a specific color profile to (std out, for saving as file) 
    profile-name
    active/not

set a schema for the output of a color-profile computer
use material-design semantic colors

command:


    tidewater-wallpaper-colors profile --list # list the profiles available
    
    *

    tidewater-wallpaper-colors profile set {profile name}

    set profile-name to (json format) 
    {root}/cache/color-profile-name

    set symlink to
    {root}/std/color-profile-name

    *

    wallpaper-colors refresh  {optional profile name} {optional path to image}

    if path to image not specified, use 
    {root}/std/wallpaper
    
    if profile name not specified, then compute all active.  
    {root}/std/color-profile-name

    compute the color profile to
    {root}/cache/color-profile-of-wallpaper/{hash of img}/{name of profile}

    json format of material design semantic color schema

    if call is "wallpaper-colors refresh"
    symlink {root}/std/color-profile-of-wallpaper
    to 
    {root}/cache/color-profile-of-wallpaper/{hash of img}/{name of profile}


daemon:
    
    monitors {root}/std/wallpaper
    monitors {root}/std/color-profile-name
    
    on change calls: 

    wallpaper-colors refresh







