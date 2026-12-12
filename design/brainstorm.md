dome-of-the-rock
=============

dome-of-the-rock is a completely comprehensive daemon that manages all aspects of a desktop environment.

dome-of-the-rock has the philosophy that "everything is a file". all data must be json.


cached data is written to an appropriate location in
{root}/cache/....

... and symlinked in 
{root}/std/....

from where it is read by consumers who need the data. 

dome-of-the-rock manages two busses. a command bus for passing commands to plugins. and an event bus that plugins can emit to. (data is json lines)

config should be provided to manage which plugins are installed. 
it should preferably be a plugin name, that is discovered  through a python namespace plugin.

the config should be fully documented.


plugin interface
================

the plugin interface should programmatically specify:
    spec of all the commands that the plugin accepts, along with arguments + types for each command.
    spec of all the events that the plugin emits, along with data + types and description of condition for emission.
    spec of all the events that the plugin listens to and reacts to, along with data + types.
    spec of the data that it caches and where it caches data in {root}/cache/...
    spec of points in {root}/std/... is symlinked to the cache, and a description of under what condition.
    spec of timed, and or regular events that are emitted. (these are usually for plugins that need to perform actions at specific times, or at regular intervals).

an interface should specify if it is a singleton or not. that means that only one plugin implementing the interface may run in a dome-of-the-rock daemon instance. 

an interface should have a name and version.

all installed plugins that implement a particular named (and versioned) interface  should be probable. 

plugins
================
plugins may supply their own interfaces, but there will be a few standard (versioned!) plugin interfaces that dome-of-the-rock will supply.

a plugin must state the interface it implements. 
a plugin must implement the stated interface exactly.

the interface info that the plugin implements must be probable from dome-of-the-rock.

a plugin is usually a thin wrapper, that calls out to another application in a subprocess (?).

plugins should not block other plugins.

plugins may use pydantic for validation of data.





