#include <chrono>
#include <cstdlib>
#include <thread>

// Standalone fixture for the launch-observation QTests. It deliberately does
// not dispatch on argv[0]: the test copies this executable to names such as
// canopyfixture and expects /proc/<pid>/comm to equal that copied file name.
// A copy of Ubuntu 26.04's /bin/sleep is a uutils multicall applet and rejects
// its own renamed identity, which made the observation cases vacuous.
int main(int argc, char **argv)
{
    if (argc != 2)
        return 2;
    char *end = nullptr;
    long seconds = std::strtol(argv[1], &end, 10);
    if (end == argv[1] || *end != '\0' || seconds < 0)
        return 2;
    std::this_thread::sleep_for(std::chrono::seconds(seconds));
    return 0;
}
