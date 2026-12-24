// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

// Never deployed. The bot injects this code at a throw-away address inside a
// read-only eth_call (state override) to simulate "buy then sell" on a token,
// with no transaction and no BNB spent. A token that can't be sold back makes
// the sell revert: that is how honeypots are caught.

interface IRouter {
    function getAmountsOut(uint amountIn, address[] calldata path) external view returns (uint[] memory);
    function swapExactETHForTokensSupportingFeeOnTransferTokens(uint, address[] calldata, address, uint) external payable;
    function swapExactTokensForETHSupportingFeeOnTransferTokens(uint, uint, address[] calldata, address, uint) external;
}

interface IERC20 {
    function balanceOf(address) external view returns (uint);
    function approve(address, uint) external returns (bool);
}

contract SwapCheck {
    function check(address router, address wbnb, address token)
        external payable
        returns (uint expectedBuy, uint gotBuy, uint expectedSell, uint gotSell, bool sellOk)
    {
        address[] memory path = new address[](2);
        path[0] = wbnb;
        path[1] = token;
        expectedBuy = IRouter(router).getAmountsOut(msg.value, path)[1];
        uint before = IERC20(token).balanceOf(address(this));
        IRouter(router).swapExactETHForTokensSupportingFeeOnTransferTokens{value: msg.value}(
            0, path, address(this), block.timestamp
        );
        gotBuy = IERC20(token).balanceOf(address(this)) - before;
        if (gotBuy == 0) return (expectedBuy, 0, 0, 0, false);

        path[0] = token;
        path[1] = wbnb;
        expectedSell = IRouter(router).getAmountsOut(gotBuy, path)[1];
        uint bnbBefore = address(this).balance;
        try IERC20(token).approve(router, type(uint).max) {} catch { return (expectedBuy, gotBuy, expectedSell, 0, false); }
        try IRouter(router).swapExactTokensForETHSupportingFeeOnTransferTokens(
            gotBuy, 0, path, address(this), block.timestamp
        ) {
            gotSell = address(this).balance - bnbBefore;
            sellOk = gotSell > 0;
        } catch {
            sellOk = false;
        }
    }

    receive() external payable {}
}
