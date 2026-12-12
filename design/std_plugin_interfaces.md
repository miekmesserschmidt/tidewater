

location plugin interface
========

{root}/std/location
the location (lat/long) of the device + all other relevant data (timezone) in json format

symlinked to

{root}/cache/location/ip # the location of the device, determined from ip
{root}/cache/location/system # the location of the device, set by the system globally
{root}/cache/location/manual # the location of the device, set by user manually

event on location change

command to set location to manual lat/lon.

weather plugin interface
========

{root}/std/weather # by default symlinked to {root}/cache/weather/{lat}/{lon} provided to by {root}/std/location

command for updating by lat/lon

event weather updated.

listens to location change


{root}/cache/weather/{lat}/{lon}/current/temp
{root}/cache/weather/{lat}/{lon}/current/cloud
{root}/cache/weather/{lat}/{lon}/current/rain
{root}/cache/weather/{lat}/{lon}/current/humidity
{root}/cache/weather/{lat}/{lon}/current/condition # code for determining icon
...

{root}/cache/weather/{lat}/{lon}/forecast/temp
{root}/cache/weather/{lat}/{lon}/forecast/cloud
{root}/cache/weather/{lat}/{lon}/forecast/rain
{root}/cache/weather/{lat}/{lon}/forecast/humidity

{root}/cache/weather/{lat}/{lon}/history/temp
{root}/cache/weather/{lat}/{lon}/history/cloud
{root}/cache/weather/{lat}/{lon}/history/rain
{root}/cache/weather/{lat}/{lon}/history/humidity

wallpaper plugin interface
===========
this is a singleton

{root}/std/wallpaper # by default symlinked to a file somewhere

emits wallpaper changed event

command to change wallpaper


wallpaper-theme-setter plugin interface
===========
this is a singleton

{root}/std/theme/colors # by default symlink to {root}/std/themes/wallpaper/colors 
this is 

{root}/std/themes/wallpaper/colors # by default symlinked to a cached color theme


listens for wallpaper change
on trigger:
ensures that the theme is computed  (can call a theme computer plugin)
updates the symlink {root}/std/themes/wallpaper/colors in std
emits wallpaper theme updated

wallpaper-theme-computer plugin interface
===========
this is NOT a singleton

listens for command (usually from wallpaper-theme-setter) to ensure that a computed theme is present. 

{root}/cache/img-themes/{hash of image}/{name of theme}/colors

emits event that theme has been computed with path to theme.