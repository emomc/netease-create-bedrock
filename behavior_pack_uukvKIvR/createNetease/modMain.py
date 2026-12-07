from mod.common.mod import Mod
import mod.server.extraServerApi as serverApi


@Mod.Binding(name="create_netease", version="0.1.4")
class CreateMod(object):
    @Mod.InitServer()
    def InitServer(self):
        serverApi.RegisterSystem("create_netease", "CreateServer", "createNetease.server.CreateServer")
